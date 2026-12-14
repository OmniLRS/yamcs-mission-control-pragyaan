package imagery;

import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;
import java.util.HashMap;
import java.util.Map;

/**
 * Reassembles the streaming images that OmniLRS sends as CCSDS Space Packets, one APID per camera
 * (OmniLRS src/tmtc/streaming_imagery_transmitter.py). Big-endian:
 *
 * <pre>
 *   primary header    6 bytes   APID, sequence flags (01 first, 00 continuation, 10 last, 11 single), count
 *   secondary header  6 bytes   generation time: uint32 seconds + uint16 1/65536 s since 1970-01-01 UTC
 *   imagery header    8 bytes   image number (uint32), fragment index (uint16), fragment count (uint16)
 *   fragment                    the next bytes of the image file
 * </pre>
 *
 * One image is in progress per APID. A packet of another image number closes the image in progress: if fragments are
 * missing, it is dropped (the packets of a UDP link can be lost). Not thread-safe; it has no Yamcs dependency.
 */
public class ImageReassembler {

    public static final int HEADER_BYTES = 20;

    /** A complete image. */
    public record Image(int apid, long number, byte[] data) {
    }

    /** What a packet led to: a complete image and/or an image dropped because fragments were missing. */
    public record Result(Image completed, Dropped dropped) {
        static final Result NOTHING = new Result(null, null);
    }

    /** An image dropped before all its fragments arrived. */
    public record Dropped(int apid, long number, int received, int count) {
    }

    private static class Pending {
        final long number;
        final byte[][] fragments;
        int received;

        Pending(long number, int count) {
            this.number = number;
            this.fragments = new byte[count][];
        }
    }

    private final Map<Integer, Pending> pending = new HashMap<>();

    /** Processes one packet; throws IllegalArgumentException if it is not a valid imagery packet. */
    public Result accept(byte[] packet) {
        if (packet.length < HEADER_BYTES) {
            throw new IllegalArgumentException("packet of " + packet.length + " bytes, shorter than its headers");
        }
        ByteBuffer buffer = ByteBuffer.wrap(packet);
        int apid = buffer.getShort(0) & 0x7FF;
        long number = buffer.getInt(12) & 0xFFFFFFFFL;
        int index = buffer.getShort(16) & 0xFFFF;
        int count = buffer.getShort(18) & 0xFFFF;
        if (count == 0 || index >= count) {
            throw new IllegalArgumentException("fragment " + index + " of " + count);
        }

        Dropped dropped = null;
        Pending image = pending.get(apid);
        if (image != null && (image.number != number || image.fragments.length != count)) {
            dropped = new Dropped(apid, image.number, image.received, image.fragments.length);
            image = null;
        }
        if (image == null) {
            image = new Pending(number, count);
            pending.put(apid, image);
        }
        if (image.fragments[index] == null) {
            image.fragments[index] = java.util.Arrays.copyOfRange(packet, HEADER_BYTES, packet.length);
            image.received++;
        }
        if (image.received < count) {
            return dropped == null ? Result.NOTHING : new Result(null, dropped);
        }
        pending.remove(apid);
        ByteArrayOutputStream data = new ByteArrayOutputStream();
        for (byte[] fragment : image.fragments) {
            data.writeBytes(fragment);
        }
        return new Result(new Image(apid, number, data.toByteArray()), dropped);
    }
}
