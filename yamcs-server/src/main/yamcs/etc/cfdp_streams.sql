-- The two streams the CfdpService of yamcs.workshop.yaml reads and writes.
--
-- Yamcs moves data between links, processors and services as streams of rows (tuples), and defines streams in its
-- StreamSQL language. The streamConfig of yamcs.workshop.yaml can only declare the standard kinds of stream (tm, tc,
-- event, ...), whose columns are fixed; a stream with other columns, or one computed from another stream, must be
-- created with StreamSQL, in a file named by streamConfig: sqlFile (this file, executed once at startup).

-- Rover -> Yamcs. The cfdp-in link (UdpTmDataLink) writes every received Space Packet into the tm stream
-- cfdp_realtime_packets, as a row whose packet column holds the whole packet. The CfdpService wants the bare CFDP PDU
-- in a column named pdu, so this stream copies the rows of cfdp_realtime_packets without the first 12 bytes: the
-- 6-byte primary header and the 6-byte time secondary header that OmniLRS puts in front of each PDU
-- (cfdp_file_transmitter.py). Only the packets of the CFDP APID are kept: their first 2 bytes are version 0, type TM,
-- secondary header flag 1 and the APID, i.e. 0x0800 + APID. The number is written by mdb/generate_mdb_rover.py from
-- apids.cfdp of mdb/mission.yaml: edit it there, not here.
create stream cfdp_pdu_in as select substring(packet, 12) as pdu from cfdp_realtime_packets
    where extract_ushort(packet, 0) = 2178

-- Yamcs -> rover. The CfdpService writes every PDU it sends back (ACK, NAK, Finished) as a row of this stream; the
-- cfdp-out link (imagery.CfdpUdpOutLink) reads them and sends them to OmniLRS over UDP. These columns are the ones the
-- CfdpService writes.
create stream cfdp_pdu_out (gentime TIMESTAMP, entityId LONG, seqNum INT, pdu BINARY)
