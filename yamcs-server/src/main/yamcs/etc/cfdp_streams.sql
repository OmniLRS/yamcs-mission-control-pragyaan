-- The two streams the CfdpService of yamcs.workshop.yaml reads and writes.
--
-- Yamcs moves data between links, processors and services as streams of rows (tuples), and defines streams in its
-- StreamSQL language. The streamConfig of yamcs.workshop.yaml can only declare the standard kinds of stream (tm, tc,
-- event, ...), whose columns are fixed; a stream with other columns, or one computed from another stream, must be
-- created with StreamSQL, in a file named by streamConfig: sqlFile (this file, executed once at startup).

-- Rover -> Yamcs. The cfdp-in link (UdpTmDataLink) writes every received Space Packet into the tm stream cfdp_tm,
-- as a row whose packet column holds the whole packet. The CfdpService wants the bare CFDP PDU in a column named
-- pdu, so this stream copies every row of cfdp_tm without the first 12 bytes: the 6-byte primary header and the
-- 6-byte time secondary header that OmniLRS puts in front of each PDU (cfdp_file_transmitter.py).
create stream cfdp_in as select substring(packet, 12) as pdu from cfdp_tm

-- Yamcs -> rover. The CfdpService writes every PDU it sends back (ACK, NAK, Finished) as a row of this stream; the
-- cfdp-out link (cfdp.CfdpUdpOutLink) reads them and sends them to OmniLRS over UDP. These columns are the ones the
-- CfdpService writes.
create stream cfdp_out (gentime TIMESTAMP, entityId LONG, seqNum INT, pdu BINARY)
