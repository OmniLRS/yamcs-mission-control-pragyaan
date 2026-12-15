package imagery;

import java.util.HashMap;
import java.util.List;
import java.util.Map;

import org.yamcs.AbstractYamcsService;
import org.yamcs.InitException;
import org.yamcs.Spec;
import org.yamcs.Spec.OptionType;
import org.yamcs.StandardTupleDefinitions;
import org.yamcs.YConfiguration;
import org.yamcs.YamcsServer;
import org.yamcs.buckets.Bucket;
import org.yamcs.events.EventProducer;
import org.yamcs.events.EventProducerFactory;
import org.yamcs.yarch.Stream;
import org.yamcs.yarch.StreamSubscriber;
import org.yamcs.yarch.Tuple;

/**
 * Turns the streaming image packets of OmniLRS into images in the Yamcs storage buckets.
 *
 * <p>Subscribes to the stream of the imagery link (imagery-in, its own link next to the TM one), reassembles the
 * fragments of each image (ImageReassembler), stores the image as {@code <bucket>_<number:04d>.png} in the bucket of
 * its stream and sets the image metadata parameters of that bucket ({@code number, name, url_storage, url_full,
 * url_full_nginx}, local parameters) on the processor. No image is dropped: an image with missing fragments is stored
 * with what was received (the missing bytes are zeros, see ImageReassembler) and reported as an IMAGE_INCOMPLETE
 * event.
 *
 * <p>The image streams (APID, bucket, metadata space system) are generated into etc/yamcs.workshop.yaml by
 * mdb/generate_mdb_rover.py, from mdb/mission.yaml (apids.image_streams): the streaming images of every rgba camera
 * and the monitoring camera.
 */
public class StreamingImageryService extends AbstractYamcsService implements StreamSubscriber {

    private record ImageStream(String bucket, String parameterPath) {
    }

    private final Map<Integer, ImageStream> imageStreams = new HashMap<>();
    private final ImageReassembler reassembler = new ImageReassembler();
    private String streamName;
    private ImageMetadataPublisher metadata;
    private Stream stream;
    private EventProducer eventProducer;
    private long storedImages;
    private long incompleteImages;

    @Override
    public Spec getSpec() {
        Spec streamSpec = new Spec();
        streamSpec.addOption("apid", OptionType.INTEGER).withRequired(true);
        streamSpec.addOption("bucket", OptionType.STRING).withRequired(true);
        streamSpec.addOption("parameterPath", OptionType.STRING).withRequired(true)
                .withDescription("Space system of the image metadata parameters, e.g. /Rover/camera/X/streaming");

        Spec spec = new Spec();
        spec.addOption("stream", OptionType.STRING).withDefault("imagery_realtime");
        ImageMetadataPublisher.addOptions(spec);
        spec.addOption("streams", OptionType.LIST).withElementType(OptionType.MAP).withSpec(streamSpec)
                .withRequired(true);
        return spec;
    }

    @Override
    public void init(String yamcsInstance, String serviceName, YConfiguration config) throws InitException {
        super.init(yamcsInstance, serviceName, config);
        streamName = config.getString("stream");
        metadata = new ImageMetadataPublisher(yamcsInstance, config, log);
        for (YConfiguration entry : config.getConfigList("streams")) {
            String path = entry.getString("parameterPath");
            metadata.checkParameters(path);
            if (imageStreams.put(entry.getInt("apid"), new ImageStream(entry.getString("bucket"), path)) != null) {
                throw new InitException("APID " + entry.getInt("apid") + " is listed twice");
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
        List<ImageReassembler.Image> pending;
        synchronized (reassembler) {
            pending = reassembler.flush();
        }
        pending.forEach(this::store);
        notifyStopped();
    }

    @Override
    public void onTuple(Stream s, Tuple tuple) {
        byte[] packet = tuple.getColumn(StandardTupleDefinitions.TM_PACKET_COLUMN);
        List<ImageReassembler.Image> closed;
        synchronized (reassembler) {
            try {
                closed = reassembler.accept(packet);
            } catch (IllegalArgumentException e) {
                log.warn("Invalid imagery packet: {}", e.getMessage());
                return;
            }
        }
        closed.forEach(this::store);
    }

    private void store(ImageReassembler.Image image) {
        ImageStream imageStream = imageStreams.get(image.apid());
        if (imageStream == null) {
            log.warn("Streaming image {} on APID {}, which has no image stream", image.number(), image.apid());
            return;
        }
        String name = String.format("%s_%04d.png", imageStream.bucket(), image.number());
        if (!image.complete()) {
            incompleteImages++;
            eventProducer.sendWarning("IMAGE_INCOMPLETE", String.format(
                    "Streaming image %s stored incomplete: %d of %d fragments received (%d incomplete so far)",
                    name, image.received(), image.count(), incompleteImages));
        }
        Bucket bucket;
        try {
            bucket = YamcsServer.getServer().getBucketManager().getBucket(imageStream.bucket());
        } catch (java.io.IOException e) {
            bucket = null;
        }
        if (bucket == null) {
            eventProducer.sendWarning("IMAGE_NOT_STORED", "No bucket " + imageStream.bucket() + " for " + name);
            return;
        }
        bucket.putObjectAsync(name, "image/png", Map.of(), image.data()).whenComplete((ok, error) -> {
            if (error != null) {
                eventProducer.sendWarning("IMAGE_NOT_STORED", "Image " + name + " not stored: " + error.getMessage());
                return;
            }
            storedImages++;
            metadata.publish(imageStream.bucket(), imageStream.parameterPath(), image.number(), name);
        });
    }

    @Override
    public String getDescription() {
        return "Streaming imagery (" + storedImages + " images stored, " + incompleteImages + " incomplete)";
    }
}
