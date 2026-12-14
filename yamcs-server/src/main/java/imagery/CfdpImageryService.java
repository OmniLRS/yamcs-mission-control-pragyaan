package imagery;

import java.util.Collections;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.yamcs.AbstractYamcsService;
import org.yamcs.InitException;
import org.yamcs.Spec;
import org.yamcs.Spec.OptionType;
import org.yamcs.YConfiguration;
import org.yamcs.YamcsServer;
import org.yamcs.cfdp.CfdpService;
import org.yamcs.events.EventProducer;
import org.yamcs.events.EventProducerFactory;
import org.yamcs.filetransfer.FileTransfer;
import org.yamcs.filetransfer.TransferMonitor;
import org.yamcs.protobuf.TransferDirection;
import org.yamcs.protobuf.TransferState;

/**
 * Sets the metadata parameters of the images OmniLRS sends over CFDP (every image but the streaming ones: on-command,
 * depth, lander, monitoring, payload).
 *
 * <p>OmniLRS (src/tmtc/cfdp_file_transmitter.py) sends each image as one CFDP class 2 transaction to the
 * CfdpService, with the destination file name {@code <bucket>:<bucket>_<number:04d>.png}; the CfdpService
 * (allowRemoteProvidedBucket) stores it in that bucket. When a transfer completes, this service sets the metadata
 * parameters of the bucket (number, name, url_*), as StreamingImageryService does for the streaming images.
 *
 * <p>A file stored in a bucket that is not listed (a destination bucket that does not exist lands in the incoming
 * bucket of the CfdpService under its full name) or with an unexpected name, and a failed transfer, are reported as
 * events. The buckets and their metadata space systems are generated into etc/yamcs.workshop.yaml by
 * mdb/generate_mdb_rover.py, from the OmniLRS config.
 */
public class CfdpImageryService extends AbstractYamcsService implements TransferMonitor {

    private static final int REMEMBERED_TRANSFERS = 1000;

    private final Map<String, String> parameterPaths = new HashMap<>(); // bucket -> metadata space system
    // Transfers already handled: a transfer can be reported in its final state more than once
    private final Set<Long> handled = Collections.synchronizedSet(Collections.newSetFromMap(
            new LinkedHashMap<Long, Boolean>() {
                @Override
                protected boolean removeEldestEntry(Map.Entry<Long, Boolean> eldest) {
                    return size() > REMEMBERED_TRANSFERS;
                }
            }));
    private String cfdpServiceName;
    private CfdpService cfdpService;
    private ImageMetadataPublisher metadata;
    private EventProducer eventProducer;

    @Override
    public Spec getSpec() {
        Spec bucketSpec = new Spec();
        bucketSpec.addOption("bucket", OptionType.STRING).withRequired(true);
        bucketSpec.addOption("parameterPath", OptionType.STRING).withRequired(true)
                .withDescription("Space system of the image metadata parameters, e.g. /Rover/camera/X/oncommand");

        Spec spec = new Spec();
        spec.addOption("cfdpService", OptionType.STRING).withDefault("cfdp")
                .withDescription("Name of the CfdpService receiving the images");
        ImageMetadataPublisher.addOptions(spec);
        spec.addOption("buckets", OptionType.LIST).withElementType(OptionType.MAP).withSpec(bucketSpec)
                .withRequired(true);
        return spec;
    }

    @Override
    public void init(String yamcsInstance, String serviceName, YConfiguration config) throws InitException {
        super.init(yamcsInstance, serviceName, config);
        cfdpServiceName = config.getString("cfdpService");
        metadata = new ImageMetadataPublisher(yamcsInstance, config, log);
        for (YConfiguration bucket : config.getConfigList("buckets")) {
            String path = bucket.getString("parameterPath");
            metadata.checkParameters(path);
            if (parameterPaths.put(bucket.getString("bucket"), path) != null) {
                throw new InitException("Bucket " + bucket.getString("bucket") + " is listed twice");
            }
        }
        eventProducer = EventProducerFactory.getEventProducer(yamcsInstance, serviceName, 10000);
    }

    @Override
    protected void doStart() {
        cfdpService = YamcsServer.getServer().getInstance(yamcsInstance).getService(CfdpService.class,
                cfdpServiceName);
        if (cfdpService == null) {
            notifyFailed(new InitException("No CfdpService named " + cfdpServiceName));
            return;
        }
        cfdpService.registerTransferMonitor(this);
        notifyStarted();
    }

    @Override
    protected void doStop() {
        if (cfdpService != null) {
            cfdpService.unregisterTransferMonitor(this);
        }
        notifyStopped();
    }

    @Override
    public void stateChanged(FileTransfer transfer) {
        if (transfer.getDirection() != TransferDirection.DOWNLOAD) {
            return;
        }
        TransferState state = transfer.getTransferState();
        if (state != TransferState.COMPLETED && state != TransferState.FAILED) {
            return; // also called on every PDU of a running transfer
        }
        if (!handled.add(transfer.getId())) {
            return;
        }
        if (state == TransferState.FAILED) {
            eventProducer.sendWarning("IMAGE_TRANSFER_FAILED", "Transfer of " + transfer.getObjectName() + " to "
                    + transfer.getBucketName() + " failed: " + transfer.getFailuredReason());
            return;
        }
        completed(transfer.getBucketName(), transfer.getObjectName());
    }

    private void completed(String bucket, String name) {
        String parameterPath = parameterPaths.get(bucket);
        if (parameterPath == null) {
            eventProducer.sendWarning("IMAGE_UNKNOWN_BUCKET", "Received " + name + " in bucket " + bucket
                    + ", which has no image metadata (does its destination bucket exist?)");
            return;
        }
        Matcher matcher = Pattern.compile(Pattern.quote(bucket) + "_(\\d+)\\.png").matcher(name);
        if (!matcher.matches()) {
            eventProducer.sendWarning("IMAGE_UNEXPECTED_NAME", "Received " + name + " in bucket " + bucket
                    + ", not named " + bucket + "_<number>.png: metadata not set");
            return;
        }
        metadata.publish(bucket, parameterPath, Long.parseLong(matcher.group(1)), name);
    }
}
