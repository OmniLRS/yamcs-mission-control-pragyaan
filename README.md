# OmniLRS - Yamcs Mission Control - Pragyaan Rover

**Mission Control System for the OmniLRS lunar rover simulator**

It is configured for the Pragyaan Rover reference mission, as defined in the December 2025 workshop organized by JAOPS in Tokyo. For more information on the workshop and relevant context, see [here](https://www.jaops.com/events/yamcs-grafana-and-lunar-simulator-workshop)

The Yamcs Mission Control System connects the target devices (from the flight model Rover on the Moon to individual engineering model components being tested) to end-users (from operators in the Mission Control Center to engineers developing hardware).
It provides a robust framework already proven in lunar rover missions and selected by space agencies to accelerate development and safely operate missions. 

The Yamcs Mission DataBase (MDB) serves as the single source of truth for all telemetry and telecommands. 
This provides a well defined interface between every system that needs to receive or transmit data from and to the rover. 
It is version controlled in this repository.
Every data from every test is stored in Yamcs archives and can be easily accessed via the Yamcs python client.

- The `mdb` folder provides the python scripts to generate the MDB. The MDB will grow iteratively as the rover designs progresses. 
- The `tmtc_mock` folder provides script for generating mock telemetry and images and receiving telecomands from Yamcs.
- The `yamcs-server` folder provides the configuration of Yamcs for this specific project.

Get started with the instructions below:

## Prerequisites
1. Java 17+ is required to run Yamcs
```bash
sudo apt install openjdk-25-jdk  # java 25
```

2. Create a virtual environment for the Yamcs python client etc

```bash
python3 -m venv .venv/workshop
source .venv/workshop/bin/activate
pip3 install -r requirements.txt
```

## Common Commands

1. (re)generate the Mission DataBase

What this ground segment expects from the rover is defined in `mdb/mission.yaml`: the rover cameras (name and type), the other image buckets, every APID (which also says which buckets are streams), the expected TM rate and the image URL bases. `load_mission()` in `mdb/mdb_utils.py` reads and checks it, and holds the rule that maps the cameras to MDB paths and storage buckets. Nothing is read from OmniLRS: OmniLRS keeps its own configuration and checks it at startup against the MDB and buckets of the running server, listing anything missing. A camera or bucket change is therefore made in both: `mdb/mission.yaml` here, the robot and controller yaml in OmniLRS.
```bash
python3 mdb/generate_mdb_rover.py
python3 mdb/generate_mdb_lander.py
python3 mdb/generate_mdb_admin.py
```
Outputs the XTCE XML files to `yamcs-server/src/main/yamcs/mdb/` for Yamcs to load them (the Ground Segment).
Nothing is copied to OmniLRS: at startup the OmniLRS rover simulation (the Space Segment) fetches the MDB from the running Yamcs server and checks its cameras, telemetry and commands against it.
Yamcs loads the MDB when the instance starts, so restart Yamcs after regenerating.

The rover telemetry reaches Yamcs as CCSDS packets on the `udp-in` link (see [TM data link](#tm-data-link)). To set it over the HTTP API instead (the telemetry mock below), generate the rover MDB with `--tm-local`: its TM parameters are then local (software-set) parameters, without encodings or packet containers. OmniLRS refuses such an MDB at startup. This fallback will be removed once the telemetry mock sends CCSDS packets.

The rover generator also writes the image buckets into `yamcs-server/src/main/yamcs/etc/yamcs.yaml`: one per camera and kind (`images_<camera>_<kind>`) plus the lander, monitoring and APXS buckets (`other_image_buckets` of `mdb/mission.yaml`). They are filesystem buckets (one directory of PNG files each, under `target/yamcs/images/`) with limits sized to keep every image of a mission (100 GiB and 1,000,000 objects per bucket; Yamcs' default is 100 MB and 1000). Directory and limits are set in `mdb/mdb_utils.py`. OmniLRS uploads into them and checks at startup that they exist; the rest of `yamcs.yaml` (comments included) is left as is.

2. Run the Yamcs Server

```bash
cd yamcs-server
./mvnw yamcs:run
```
Starts Yamcs Web on http://localhost:8090 with instance `workshop`.

3. Run TMTC Mocks

In separate terminals (with the venv activated; the image mocks take the cameras and buckets from `mdb/mission.yaml`):

```bash
# Telemetry simulator (1 Hz sinusoidal parameters) -> see values update in Yamcs Web / Telemetry / Parameters
# Sets the values over the HTTP API: needs a rover MDB generated with --tm-local (Yamcs rejects telemetered parameters)
python3 tmtc_mock/telemetry/generate_tm.py

# Streaming images (low-res, every 5s, one per rgba camera) -> see images in Yamcs web / Storage / Preview Panel
python3 tmtc_mock/images/generate_image_stream.py

# On-command images (listens for telecommands from Yamcs and generates hi-res camera images)
# Send commands via Yamcs Web / Commanding / Send a Command / Rover / camera / camera_capture_high (pick a camera_name)
python3 tmtc_mock/images/generate_image_oncommand.py
```

## TM data link

OmniLRS sends the rover telemetry as CCSDS Space Packets (CCSDS 133.0-B), one per UDP datagram, to the `udp-in` link on port 10026 (`yamcs-server/src/main/yamcs/etc/yamcs.workshop.yaml`). The layout of every packet is defined once, in the "TM data link" section of `mdb/generate_mdb_rover.py`. At startup OmniLRS reads the packet containers from the server MDB and encodes the packets from them, so a change there needs no change in OmniLRS (its startup check reports any parameter it collects that is in no packet, and any packet parameter it does not collect).

| Bytes | Field |
|---|---|
| 0-1 | version 0, type TM, secondary header flag 1, APID (11 bits) |
| 2-3 | sequence flags `11` (standalone), source sequence count per APID (14 bits) |
| 4-5 | packet data length (total length - 7) |
| 6-11 | generation time: uint32 seconds + uint16 1/65536 s since 1970-01-01 UTC (OmniLRS wall clock) |
| 12- | the parameters of the packet container, in order, big-endian, each with its own size (`bits` of the parameter, enumerations as uint8) |

| APID | Packet | Parameters |
|---|---|---|
| 100 | `tm_hk` | OBC state, CPU, RAM, disk, uptime; GO/NOGO; solar panel state; radio RSSI |
| 101 | `tm_power` | battery charge and voltage, total currents in/out, current draw per device |
| 102 | `tm_thermal` | the seven temperatures |
| 103 | `tm_nav` | ground truth pose, IMU accelerometer, gyroscope, orientation |
| 104 | `tm_motors` | motor currents and encoders |
| 105 | `tm_neutron` | neutron counts (only while the spectrometer is on) |
| 110, 111 | `tm_streaming_<camera>` | streaming telemetry of NavCam_left, NavCam_right (`apids.streaming_tm` of `mdb/mission.yaml`) |

Every APID of the rover (TM, streaming telemetry, image streams, CFDP) is set in `mdb/mission.yaml`; `load_mission()` checks that they are distinct. The image stream and CFDP APIDs are also in the MDB, as containers under `/Rover/datalink` that carry only the APID condition (the realtime processor never sees those packets): OmniLRS reads them from the server at startup, as it does the TM packets.

OmniLRS sends every packet every `tm_transmission` seconds of simulation time (controller yaml) once all of its parameters have a value, whether or not they changed, so that a packet that stops arriving means a problem rather than steady values. Yamcs takes the packet time from the secondary header and the sequence count from the primary header (`CfsPacketPreprocessor`); a gap in the sequence count of an APID (a lost packet, or an OmniLRS restart) is reported as a `SEQ_COUNT_JUMP` event. The packets are archived (`XtceTmRecorder`, Yamcs Web / Telemetry / Packets).

## Streaming imagery link

The streaming images of the rover cameras, and the images of the monitoring camera, do not use the TM link: OmniLRS cuts each streaming image (the PNG of the frame, after its simulated H.264 compression and packet loss) into CCSDS Space Packets and sends them to their own link, `imagery-in`, on port 10027, which feeds its own stream, `imagery_realtime`. That stream is not processed by the realtime processor and its packets are not archived: `StreamingImageryService` (`yamcs-server/src/main/java/imagery`) reassembles the fragments of each image, stores it as `<bucket>_<number:04d>.png` in the bucket of its stream (the camera's streaming bucket, or `images_monitoring`), and sets the image metadata parameters of that bucket (`number`, `name`, `url_*`), as `CfdpImageryService` does for the other images (see below).

| Bytes | Field |
|---|---|
| 0-1 | version 0, type TM, secondary header flag 1, APID of the image stream (`apids.image_streams` of `mdb/mission.yaml`): 120 NavCam_left, 121 NavCam_right, 122 monitoring camera |
| 2-3 | sequence flags (`01` first, `00` continuation, `10` last fragment, `11` image in one packet), source sequence count per APID |
| 4-5 | packet data length (total length - 7) |
| 6-11 | generation time, as in the TM packets |
| 12-15 | image number (uint32) |
| 16-17 | fragment index (uint16) |
| 18-19 | fragment count (uint16) |
| 20- | the next bytes of the PNG (at most `imagery_max_payload_size` of the OmniLRS `cfg/mode/Yamcs.yaml`) |

OmniLRS paces the packets at `imagery_bitrate` (8 Mbit/s): sent at once, an image overflows the receive buffer of the UDP link. No image is dropped: an image with missing fragments is stored with what arrived (the missing bytes are zeros, so a PNG shows its part before the first gap) and reported as an `IMAGE_INCOMPLETE` event, and the lost packets also show as `SEQ_COUNT_JUMP` events of its APID. `mdb/generate_mdb_rover.py` writes the image streams of the service (APID, bucket, metadata space system) and the URL bases into `etc/yamcs.workshop.yaml`. The service is built with the server (`mvn yamcs:run`) and its reassembly is unit tested (`mvn test`).

## CFDP file transfer of the other images

The on-command, depth, lander and payload images are files sent by OmniLRS with CFDP (CCSDS File Delivery Protocol, CCSDS 727.0-B), class 2: one transaction per image, acknowledged, lost file data requested again with NAKs. OmniLRS is the CFDP entity `rover` (id 2), Yamcs the entity `ground` (id 1), with 2-byte entity IDs and 4-byte sequence numbers (`org.yamcs.cfdp.CfdpService` named `cfdp` in `etc/yamcs.workshop.yaml`).

- **Rover to ground**: each PDU in a CCSDS TM Space Packet on APID 130, with the 12-byte header of the TM packets, to the `cfdp-in` link (UDP port 10028, stream `cfdp_realtime_packets`). The `cfdp_pdu_in` stream the CfdpService reads is that stream without the 12 bytes, and only of the CFDP APID (`etc/cfdp_streams.sql`).
- **Ground to rover**: the ACK, NAK and Finished PDUs of the CfdpService (stream `cfdp_pdu_out`), each in a CCSDS TC Space Packet on APID 130 (no secondary header; `apids.cfdp` of `mdb/mission.yaml`, written into the link and the stream filter by `mdb/generate_mdb_rover.py`), sent by the `cfdp-out` link (`imagery.CfdpUdpOutLink`, `yamcs-server/src/main/java/imagery`) to UDP port 10029 of OmniLRS.

OmniLRS names each file `<bucket>:<bucket>_<number:04d>.png`, and the CfdpService stores it in that bucket (`allowRemoteProvidedBucket`). When a transfer completes, `CfdpImageryService` sets the image metadata parameters of the bucket (`number`, `name`, `url_*`); a failed transfer is reported as an `IMAGE_TRANSFER_FAILED` event. A destination bucket that does not exist puts the file in the `cfdp_incoming` bucket under its full name, reported as an `IMAGE_UNKNOWN_BUCKET` event. `mdb/generate_mdb_rover.py` writes the buckets of the service (every image bucket but the streaming ones, with their metadata space system) and the URL bases into `etc/yamcs.workshop.yaml`. The transfers are listed on the File Transfer page of Yamcs Web, and the CfdpService reports each as `TRANSFER_STARTED` and `TRANSFER_COMPLETED` events.

## Documentation

[Yamcs documentation](https://docs.yamcs.org/)

[Yamcs - OmniLRS interface documentation in the Wiki - coming soon](https://github.com/OmniLRS/OmniLRS/wiki)
