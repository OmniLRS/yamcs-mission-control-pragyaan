package imagery;

import java.util.List;
import java.util.Map;

import org.yamcs.InitException;
import org.yamcs.Processor;
import org.yamcs.Spec;
import org.yamcs.Spec.OptionType;
import org.yamcs.YConfiguration;
import org.yamcs.YamcsServer;
import org.yamcs.logging.Log;
import org.yamcs.mdb.Mdb;
import org.yamcs.mdb.MdbFactory;
import org.yamcs.parameter.ParameterValue;
import org.yamcs.parameter.SoftwareParameterManager;
import org.yamcs.parameter.Value;
import org.yamcs.utils.ValueUtility;
import org.yamcs.xtce.DataSource;
import org.yamcs.xtce.Parameter;

/**
 * Sets the metadata parameters of an image stored in a bucket: number, name, url_storage, url_full and
 * url_full_nginx, under the metadata space system of the bucket (mdb/mission.yaml: /Rover/camera/<camera>/<kind> for a camera
 * bucket, other_image_buckets otherwise). Shared by the services that store the images OmniLRS sends:
 * StreamingImageryService (streaming images) and CfdpImageryService (every other image, over CFDP).
 */
final class ImageMetadataPublisher {

    static final List<String> FIELDS = List.of("number", "name", "url_storage", "url_full", "url_full_nginx");

    private final String yamcsInstance;
    private final String processorName;
    private final String urlFull;
    private final String urlFullNginx;
    private final Log log;

    /** Adds the options of the publisher (processor, urlFull, urlFullNginx) to the spec of a service. */
    static void addOptions(Spec spec) {
        spec.addOption("processor", OptionType.STRING).withDefault("realtime")
                .withDescription("Processor receiving the image metadata parameters");
        spec.addOption("urlFull", OptionType.STRING).withRequired(true)
                .withDescription("Base of url_full, e.g. http://localhost:8090");
        spec.addOption("urlFullNginx", OptionType.STRING).withRequired(true)
                .withDescription("Base of url_full_nginx, e.g. https://example.com/yamcs");
    }

    ImageMetadataPublisher(String yamcsInstance, YConfiguration config, Log log) {
        this.yamcsInstance = yamcsInstance;
        this.processorName = config.getString("processor");
        this.urlFull = config.getString("urlFull");
        this.urlFullNginx = config.getString("urlFullNginx");
        this.log = log;
    }

    /** Fails if the MDB lacks one of the metadata parameters under parameterPath. */
    void checkParameters(String parameterPath) throws InitException {
        Mdb mdb = MdbFactory.getInstance(yamcsInstance);
        for (String field : FIELDS) {
            if (mdb.getParameter(parameterPath + "/" + field) == null) {
                throw new InitException("No parameter " + parameterPath + "/" + field + " in the MDB");
            }
        }
    }

    /** Sets the metadata parameters of image `name` (number `number`), stored in `bucket`. */
    void publish(String bucket, String parameterPath, long number, String name) {
        Processor processor = YamcsServer.getServer().getProcessor(yamcsInstance, processorName);
        if (processor == null) {
            log.warn("No processor {}: metadata of {} not set", processorName, name);
            return;
        }
        SoftwareParameterManager manager = processor.getParameterProcessorManager()
                .getSoftwareParameterManager(DataSource.LOCAL);
        String urlStorage = "/storage/buckets/" + bucket + "/objects/" + name;
        Map<String, Value> values = Map.of(
                "number", ValueUtility.getUint32Value((int) number),
                "name", ValueUtility.getStringValue(name),
                "url_storage", ValueUtility.getStringValue(urlStorage),
                "url_full", ValueUtility.getStringValue(urlFull + "/api" + urlStorage),
                "url_full_nginx", ValueUtility.getStringValue(urlFullNginx + "/api" + urlStorage));
        Mdb mdb = MdbFactory.getInstance(yamcsInstance);
        List<ParameterValue> pvs = values.entrySet().stream().map(entry -> {
            Parameter parameter = mdb.getParameter(parameterPath + "/" + entry.getKey());
            ParameterValue pv = new ParameterValue(parameter);
            pv.setEngValue(entry.getValue());
            return pv;
        }).toList();
        manager.updateParameters(pvs);
    }
}
