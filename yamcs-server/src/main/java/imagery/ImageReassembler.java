package imagery;

import java.nio.ByteBuffer;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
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
 * missing (the packets of a UDP link can be lost), the image is still returned, with what was received. OmniLRS cuts
 * an image into fragments of the same size (all but the last), so each received fragment is put at its offset in the
 * file and the missing ones are filled with zeros: a PNG then shows its part before the first missing fragment. Late
 * fragments of an image already closed are ignored, so that they do not replace it. Not thread-safe; it has no Yamcs
 * dependency.
 */
public class ImageReassembler {

    public static final int HEADER_BYTES = 20;

    /** An image, complete or not: {@code received} of its {@code count} fragments are in {@code data}. */
    public record Image(int apid, long number, byte[] data, int received, int count) {
        public boolean complete() {
            return received == count;
        }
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
    private final Map<Integer, Long> lastClosed = new HashMap<>();

    /**
     * Processes one packet and returns the images it closes, in order: the incomplete image in progress if the packet
     * starts another one, and the image of the packet if it is now complete. Throws IllegalArgumentException if it is
     * not a valid imagery packet.
     */
    public List<Image> accept(byte[] packet) {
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

        List<Image> closed = new ArrayList<>(2);
        if (Long.valueOf(number).equals(lastClosed.get(apid))) {
            return closed; // late fragment of the image just closed: it must not close the image in progress
        }
        Pending image = pending.get(apid);
        if (image != null && (image.number != number || image.fragments.length != count)) {
            closed.add(close(apid, image));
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
        if (image.received == count) {
            closed.add(close(apid, image));
        }
        return closed;
    }

    /** Closes and returns the images in progress (all incomplete), e.g. when the service stops. */
    public List<Image> flush() {
        List<Image> closed = new ArrayList<>();
        for (Map.Entry<Integer, Pending> entry : List.copyOf(pending.entrySet())) {
            closed.add(close(entry.getKey(), entry.getValue()));
        }
        return closed;
    }

    private Image close(int apid, Pending image) {
        pending.remove(apid);
        lastClosed.put(apid, image.number);
        return new Image(apid, image.number, join(image.fragments), image.received, image.fragments.length);
    }

    /** The file: each fragment at its offset, the missing ones filled with zeros. */
    private static byte[] join(byte[][] fragments) {
        int last = fragments.length - 1;
        int size = -1; // size of the fragments before the last, known from any of them
        for (int i = 0; i < last && size < 0; i++) {
            if (fragments[i] != null) {
                size = fragments[i].length;
            }
        }
        if (size < 0) { // only the last fragment was received: its offset is unknown
            return fragments[last] == null ? new byte[0] : fragments[last];
        }
        byte[] lastFragment = fragments[last];
        byte[] data = new byte[last * size + (lastFragment == null ? 0 : lastFragment.length)];
        for (int i = 0; i < fragments.length; i++) {
            if (fragments[i] != null) { // min: a fragment longer than the others (not sent by OmniLRS) is cut
                int length = Math.min(fragments[i].length, data.length - i * size);
                System.arraycopy(fragments[i], 0, data, i * size, length);
            }
        }
        return data;
    }
}
