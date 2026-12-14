package imagery;

import java.util.HashMap;
import java.util.List;
import java.util.Map;

import org.yamcs.AbstractYamcsService;
import org.yamcs.InitException;
import org.yamcs.Processor;
import org.yamcs.Spec;
import org.yamcs.Spec.OptionType;
import org.yamcs.StandardTupleDefinitions;
import org.yamcs.YConfiguration;
import org.yamcs.YamcsServer;
import org.yamcs.buckets.Bucket;
import org.yamcs.events.EventProducer;
import org.yamcs.events.EventProducerFactory;
import org.yamcs.mdb.Mdb;
import org.yamcs.mdb.MdbFactory;
import org.yamcs.parameter.ParameterValue;
import org.yamcs.parameter.SoftwareParameterManager;
import org.yamcs.parameter.Value;
import org.yamcs.utils.ValueUtility;
import org.yamcs.xtce.DataSource;
import org.yamcs.xtce.Parameter;
import org.yamcs.yarch.Stream;
import org.yamcs.yarch.StreamSubscriber;
import org.yamcs.yarch.Tuple;

/**
 * Turns the streaming image packets of OmniLRS into images in the Yamcs storage buckets.
 *
 * <p>Subscribes to the stream of the imagery link (imagery-in, its own link next to the TM one), reassembles the
 * fragments of each image (ImageReassembler), stores the image as {@code <bucket>_<number:04d>.png} in the bucket of
 * its camera and sets the image metadata parameters of that bucket ({@code number, name, url_storage, url_full,
 * url_full_nginx}, local parameters) on the processor, as OmniLRS does for the images it uploads itself. An image with
 * a missing fragment is dropped and reported as an event.
 *
 * <p>The cameras (APID, bucket, metadata space system) are generated into etc/yamcs.workshop.yaml by
 * mdb/generate_mdb_rover.py, from the OmniLRS naming rule (camera_naming.streaming_imagery_apids).
 */
public class StreamingImageryService extends AbstractYamcsService implements StreamSubscriber {

    private record Camera(String bucket, String parameterPath) {
    }

    private final Map<Integer, Camera> cameras = new HashMap<>();
    private final ImageReassembler reassembler = new ImageReassembler();
    private String streamName;
    private String processorName;
    private String urlFull;
    private String urlFullNginx;
    private Stream stream;
    private EventProducer eventProducer;
    private long storedImages;
    private long droppedImages;

    @Override
    public Spec getSpec() {
        Spec cameraSpec = new Spec();
        cameraSpec.addOption("apid", OptionType.INTEGER).withRequired(true);
        cameraSpec.addOption("bucket", OptionType.STRING).withRequired(true);
        cameraSpec.addOption("parameterPath", OptionType.STRING).withRequired(true)
                .withDescription("Space system of the image metadata parameters, e.g. /Rover/camera/X/streaming");

        Spec spec = new Spec();
        spec.addOption("stream", OptionType.STRING).withDefault("imagery_realtime");
        spec.addOption("processor", OptionType.STRING).withDefault("realtime")
                .withDescription("Processor receiving the image metadata parameters");
        spec.addOption("urlFull", OptionType.STRING).withRequired(true)
                .withDescription("Base of url_full, e.g. http://localhost:8090");
        spec.addOption("urlFullNginx", OptionType.STRING).withRequired(true)
                .withDescription("Base of url_full_nginx, e.g. https://example.com/yamcs");
        spec.addOption("cameras", OptionType.LIST).withElementType(OptionType.MAP).withSpec(cameraSpec)
                .withRequired(true);
        return spec;
    }

    @Override
    public void init(String yamcsInstance, String serviceName, YConfiguration config) throws InitException {
        super.init(yamcsInstance, serviceName, config);
        streamName = config.getString("stream");
        processorName = config.getString("processor");
        urlFull = config.getString("urlFull");
        urlFullNginx = config.getString("urlFullNginx");
        Mdb mdb = MdbFactory.getInstance(yamcsInstance);
        for (YConfiguration camera : config.getConfigList("cameras")) {
            String path = camera.getString("parameterPath");
            for (String field : List.of("number", "name", "url_storage", "url_full", "url_full_nginx")) {
                if (mdb.getParameter(path + "/" + field) == null) {
                    throw new InitException("No parameter " + path + "/" + field + " in the MDB");
                }
            }
            if (cameras.put(camera.getInt("apid"), new Camera(camera.getString("bucket"), path)) != null) {
                throw new InitException("APID " + camera.getInt("apid") + " is listed twice");
            }
        }
        eventProducer = EventProducerFactory.getEventProducer(yamcsInstance, serviceName, 10000);
    }

    @Override
    protected void doStart() {
        stream = findStream(streamName);
        stream.addSubscriber(this);
        notifyStarted();
    }

    @Override
    protected void doStop() {
        if (stream != null) {
            stream.removeSubscriber(this);
        }
        notifyStopped();
    }

    @Override
    public void onTuple(Stream s, Tuple tuple) {
        byte[] packet = tuple.getColumn(StandardTupleDefinitions.TM_PACKET_COLUMN);
        ImageReassembler.Result result;
        synchronized (reassembler) {
            try {
                result = reassembler.accept(packet);
            } catch (IllegalArgumentException e) {
                log.warn("Invalid imagery packet: {}", e.getMessage());
                return;
            }
        }
        if (result.dropped() != null) {
            ImageReassembler.Dropped d = result.dropped();
            droppedImages++;
            eventProducer.sendWarning("IMAGE_INCOMPLETE", String.format(
                    "Streaming image %d of APID %d dropped: %d of %d fragments received (%d dropped so far)",
                    d.number(), d.apid(), d.received(), d.count(), droppedImages));
        }
        if (result.completed() != null) {
            store(result.completed());
        }
    }

    private void store(ImageReassembler.Image image) {
        Camera camera = cameras.get(image.apid());
        if (camera == null) {
            log.warn("Streaming image {} on APID {}, which has no camera", image.number(), image.apid());
            return;
        }
        String name = String.format("%s_%04d.png", camera.bucket(), image.number());
        Bucket bucket;
        try {
            bucket = YamcsServer.getServer().getBucketManager().getBucket(camera.bucket());
        } catch (java.io.IOException e) {
            bucket = null;
        }
        if (bucket == null) {
            eventProducer.sendWarning("IMAGE_NOT_STORED", "No bucket " + camera.bucket() + " for " + name);
            return;
        }
        bucket.putObjectAsync(name, "image/png", Map.of(), image.data()).whenComplete((ok, error) -> {
            if (error != null) {
                eventProducer.sendWarning("IMAGE_NOT_STORED", "Image " + name + " not stored: " + error.getMessage());
                return;
            }
            storedImages++;
            publishMetadata(camera, image.number(), name);
        });
    }

    /** The same metadata parameters OmniLRS sets for the images it uploads itself (images_handler.py). */
    private void publishMetadata(Camera camera, long number, String name) {
        Processor processor = YamcsServer.getServer().getProcessor(yamcsInstance, processorName);
        if (processor == null) {
            log.warn("No processor {}: metadata of {} not set", processorName, name);
            return;
        }
        SoftwareParameterManager manager = processor.getParameterProcessorManager()
                .getSoftwareParameterManager(DataSource.LOCAL);
        String urlStorage = "/storage/buckets/" + camera.bucket() + "/objects/" + name;
        Map<String, Value> values = Map.of(
                "number", ValueUtility.getUint32Value((int) number),
                "name", ValueUtility.getStringValue(name),
                "url_storage", ValueUtility.getStringValue(urlStorage),
                "url_full", ValueUtility.getStringValue(urlFull + "/api" + urlStorage),
                "url_full_nginx", ValueUtility.getStringValue(urlFullNginx + "/api" + urlStorage));
        Mdb mdb = MdbFactory.getInstance(yamcsInstance);
        List<ParameterValue> pvs = values.entrySet().stream().map(entry -> {
            Parameter parameter = mdb.getParameter(camera.parameterPath() + "/" + entry.getKey());
            ParameterValue pv = new ParameterValue(parameter);
            pv.setEngValue(entry.getValue());
            return pv;
        }).toList();
        manager.updateParameters(pvs);
    }

    @Override
    public String getDescription() {
        return "Streaming imagery (" + storedImages + " images stored, " + droppedImages + " dropped)";
    }
}
