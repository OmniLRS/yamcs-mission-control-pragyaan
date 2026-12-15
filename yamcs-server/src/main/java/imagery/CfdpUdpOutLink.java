package imagery;

import java.io.IOException;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetSocketAddress;
import java.nio.ByteBuffer;

import org.yamcs.ConfigurationException;
import org.yamcs.Spec;
import org.yamcs.Spec.OptionType;
import org.yamcs.YConfiguration;
import org.yamcs.tctm.AbstractLink;
import org.yamcs.yarch.Stream;
import org.yamcs.yarch.StreamSubscriber;
import org.yamcs.yarch.Tuple;
import org.yamcs.yarch.YarchDatabase;

/**
 * Sends the CFDP PDUs the CfdpService emits on its out stream (ACK, NAK and Finished PDUs of the class 2 transfers
 * OmniLRS makes) back to OmniLRS, one CCSDS Space Packet per UDP datagram. None of the built-in links takes the
 * {@code (gentime, entityId, seqNum, pdu)} tuples of that stream: UdpTcDataLink sends commands.
 *
 * <p>Each PDU is wrapped in a TC Space Packet (CCSDS 133.0-B, big-endian): version 0, type TC, no secondary header,
 * the configured APID, sequence flags 0b11 (standalone), a sequence count (14 bits), packet data length = PDU length
 * - 1; then the PDU. OmniLRS (src/tmtc/cfdp_file_transmitter.py) unwraps it.
 *
 * <p>A disabled link drops the PDUs: the CFDP procedures of both sides recover them (OmniLRS resends its EOF until it
 * is acknowledged, the CfdpService resends its NAKs and Finished PDU).
 */
public class CfdpUdpOutLink extends AbstractLink implements StreamSubscriber {

    private static final int PRIMARY_HEADER_BYTES = 6;
    private static final int SEQUENCE_COUNT_MODULO = 1 << 14;

    private String streamName;
    private InetSocketAddress target;
    private int apid;
    private int sequenceCount;
    private DatagramSocket socket;
    private Stream stream;

    @Override
    public Spec getSpec() {
        Spec spec = getDefaultSpec();
        spec.addOption("host", OptionType.STRING).withDefault("localhost");
        spec.addOption("port", OptionType.INTEGER).withRequired(true);
        spec.addOption("apid", OptionType.INTEGER).withRequired(true)
                .withDescription("APID of the TC Space Packets carrying the PDUs");
        return spec;
    }

    @Override
    public void init(String yamcsInstance, String linkName, YConfiguration config) throws ConfigurationException {
        super.init(yamcsInstance, linkName, config);
        streamName = config.getString("stream", "cfdp_pdu_out");
        target = new InetSocketAddress(config.getString("host"), config.getInt("port"));
        apid = config.getInt("apid");
        if (apid < 0 || apid > 0x7FF) {
            throw new ConfigurationException("apid must be between 0 and 2047, got " + apid);
        }
    }

    @Override
    protected void doStart() {
        stream = YarchDatabase.getInstance(yamcsInstance).getStream(streamName);
        if (stream == null) {
            notifyFailed(new ConfigurationException("No stream named " + streamName));
            return;
        }
        try {
            socket = new DatagramSocket();
        } catch (IOException e) {
            notifyFailed(e);
            return;
        }
        stream.addSubscriber(this);
        notifyStarted();
    }

    @Override
    protected void doStop() {
        if (stream != null) {
            stream.removeSubscriber(this);
        }
        if (socket != null) {
            socket.close();
        }
        notifyStopped();
    }

    @Override
    public void onTuple(Stream s, Tuple tuple) {
        if (!isRunningAndEnabled()) {
            return;
        }
        byte[] pdu = (byte[]) tuple.getColumn("pdu");
        byte[] packet = spacePacket(pdu);
        try {
            socket.send(new DatagramPacket(packet, packet.length, target));
            dataOut(1, packet.length);
        } catch (IOException e) {
            log.warn("PDU not sent to {}: {}", target, e.toString());
        }
    }

    private synchronized byte[] spacePacket(byte[] pdu) {
        ByteBuffer buffer = ByteBuffer.allocate(PRIMARY_HEADER_BYTES + pdu.length);
        buffer.putShort((short) ((1 << 12) | apid)); // version 0, type TC, no secondary header
        buffer.putShort((short) ((0b11 << 14) | sequenceCount));
        buffer.putShort((short) (pdu.length - 1));
        buffer.put(pdu);
        sequenceCount = (sequenceCount + 1) % SEQUENCE_COUNT_MODULO;
        return buffer.array();
    }

    @Override
    protected Status connectionStatus() {
        return Status.OK;
    }

    @Override
    public String getDetailedStatus() {
        return isDisabled() ? "DISABLED" : "OK, sending to " + target.getHostString() + ":" + target.getPort();
    }
}
