import argparse

import yamcs.pymdb as MDB

from mdb_utils import (
    BUCKET_PREFIX,
    CAMERA_COMMAND_TYPE,
    CAMERA_NAME_ARG,
    IMAGE_META_FIELDS,
    camera_system,
    load_mission,
    meta_path,
    streaming_param,
    write_cfdp_imagery,
    write_cfdp_stream_filter,
    write_image_buckets,
    write_link_args,
    write_mdb,
    write_streaming_imagery,
)

parser = argparse.ArgumentParser(description="Generate the rover MDB XML and the image configuration of Yamcs.")
# TODO: remove this fallback once the telemetry mock sends CCSDS packets
parser.add_argument(
    "--tm-local",
    action="store_true",
    help="define the rover TM as local parameters set over the HTTP API (tmtc_mock/telemetry/generate_tm.py), "
    "instead of telemetered parameters decoded from CCSDS packets on the udp-in link (what OmniLRS sends)",
)
args = parser.parse_args()

# Cameras, image buckets, APIDs, rates and URLs: mdb/mission.yaml
mission = load_mission()

# Rover TM reaches Yamcs as CCSDS Space Packets on the udp-in link (see "TM data link" below): the parameters are
# telemetered, with a data encoding, and decoded from the packet containers.
# With --tm-local they are local (software-set) parameters instead, without encodings or containers, set over the
# HTTP API by the telemetry mock. OmniLRS refuses such an MDB at startup.
TM_SOURCE = MDB.DataSource.LOCAL if args.tm_local else MDB.DataSource.TELEMETERED

rover = MDB.System("Rover")

# Create subsystems for organizing telemetry and telecommands (TMTC)
system_subsystem = MDB.Subsystem(rover, "system", short_description="System-level TMTC")
power_subsystem = MDB.Subsystem(rover, "power", short_description="Power management TMTC")
motor_subsystem = MDB.Subsystem(rover, "motor", short_description="Motor and drive TMTC")
camera_subsystem = MDB.Subsystem(rover, "camera", short_description="Camera control TMTC")
payload_subsystem = MDB.Subsystem(rover, "payload", short_description="Payload configuration TMTC")

# Create sub-subsystems for organizing payload-specific telemetry
# (camera image metadata space systems are created per robot camera, see "Camera telemetry" below)
images_apxs_subsystem = MDB.Subsystem(
    payload_subsystem,
    "images_apxs",
    short_description="APXS capture metadata",
)

###################
#### Telemetry ####
###################

# Payload: Neutron Spectrometer 
neutron_counts = MDB.IntegerParameter(
    system=rover,
    name="neutron_counts",
    signed=True,
    minimum=0,
    bits=32,
    data_source=TM_SOURCE,
    short_description="Neutron spectrometer counts",
    units="counts",
)

# On Board Computer
obc_state = MDB.EnumeratedParameter(
    system=rover,
    name="obc_state",
    choices=[
        (0, "OFF"),
        (1, "BOOT"),
        (2, "IDLE"),
        (3, "CAMERA"),
        (4, "MOTOR"),
        (5, "SAFE"),
        (6, "ERROR"),
    ],
    data_source=TM_SOURCE,
    short_description="On-Board Computer state",
)

obc_cpu_usage = MDB.IntegerParameter(
    system=rover,
    name="obc_cpu_usage",
    signed=False,
    bits=8,
    minimum=0,
    maximum=100,
    data_source=TM_SOURCE,
    short_description="On-Board Computer CPU usage",
    units="%",
)

obc_ram_usage = MDB.IntegerParameter(
    system=rover,
    name="obc_ram_usage",
    signed=False,
    bits=8,
    minimum=0,
    maximum=100,
    data_source=TM_SOURCE,
    short_description="On-Board Computer RAM usage",
    units="%",
)

obc_disk_usage = MDB.IntegerParameter(
    system=rover,
    name="obc_disk_usage",
    signed=False,
    bits=8,
    minimum=0,
    maximum=100,
    data_source=TM_SOURCE,
    short_description="On-Board Computer disk usage",
    units="%",
)

obc_uptime = MDB.FloatParameter(
    system=rover,
    name="obc_uptime",
    bits=32,
    minimum=0.0,
    data_source=TM_SOURCE,
    short_description="On-Board Computer uptime",
    units="s",
)

# Mission Status
go_nogo = MDB.EnumeratedParameter(
    system=rover,
    name="go_nogo",
    choices=[
        (0, "NOGO"),
        (1, "GO"),
    ],
    data_source=TM_SOURCE,
    short_description="Current GO/NOGO mission status",
)

solar_panel_state = MDB.EnumeratedParameter(
    system=rover,
    name="solar_panel_state",
    choices=[
        (0, "STOWED"),
        (1, "DEPLOYED"),
    ],
    data_source=TM_SOURCE,
    short_description="Deployment state of the solar panel",
)


# Ground Truth Pose: position (x, y, z) and orientation (w, x, y, z)
pose_ground_truth = MDB.AggregateParameter(
    system=rover,
    name="pose_ground_truth",
    members=[
        MDB.AggregateMember(
            name="position",
            members=[
                MDB.FloatMember(
                    name="x",
                    bits=32,
                    units="m",
                    short_description="X coordinate",
                ),
                MDB.FloatMember(
                    name="y",
                    bits=32,
                    units="m",
                    short_description="Y coordinate",
                ),
                MDB.FloatMember(
                    name="z",
                    bits=32,
                    units="m",
                    short_description="Z coordinate",
                ),
            ],
            short_description="3D position in Cartesian coordinates",
        ),
        MDB.AggregateMember(
            name="orientation",
            members=[
                MDB.FloatMember(
                    name="w",
                    bits=32,
                    minimum=-1.0,
                    maximum=1.0,
                    short_description="Quaternion W (scalar component)",
                ),
                MDB.FloatMember(
                    name="x",
                    bits=32,
                    minimum=-1.0,
                    maximum=1.0,
                    short_description="Quaternion X component",
                ),
                MDB.FloatMember(
                    name="y",
                    bits=32,
                    minimum=-1.0,
                    maximum=1.0,
                    short_description="Quaternion Y component",
                ),
                MDB.FloatMember(
                    name="z",
                    bits=32,
                    minimum=-1.0,
                    maximum=1.0,
                    short_description="Quaternion Z component",
                ),
            ],
            short_description="3D orientation as quaternion (w, x, y, z)",
        ),
    ],
    data_source=TM_SOURCE,
    short_description="Ground truth pose with position and orientation",
)


# IMU
# OmniLRS sends the raw sensor values in SI units (rad, rad/s, m/s^2), without conversion.
# Yamcs derives imu_orientation_deg and imu_gyroscope_deg from them for the operators (see "Derived parameters").
ANGLE_LIMIT_RAD = 3.1416  # pi rounded up: pi stored as a 32-bit float (3.1415927) is in the range

orientation = MDB.AggregateParameter(
    system=rover,
    name="imu_orientation",
    members=[
        MDB.FloatMember(
            name="roll",
            bits=32,
            minimum=-ANGLE_LIMIT_RAD,
            maximum=ANGLE_LIMIT_RAD,
            units="rad",
        ),
        MDB.FloatMember(
            name="pitch",
            bits=32,
            minimum=-ANGLE_LIMIT_RAD,
            maximum=ANGLE_LIMIT_RAD,
            units="rad",
        ),
        MDB.FloatMember(
            name="yaw",
            bits=32,
            minimum=-ANGLE_LIMIT_RAD,
            maximum=ANGLE_LIMIT_RAD,
            units="rad",
        ),
    ],
    data_source=TM_SOURCE,
    short_description="Orientation data with roll, pitch, and yaw",
)

accelerometer = MDB.AggregateParameter(
    system=rover,
    name="imu_accelerometer",
    members=[
        MDB.FloatMember(
            name="ax",
            bits=32,
            units="m/s^2",
        ),
        MDB.FloatMember(
            name="ay",
            bits=32,
            units="m/s^2",
        ),
        MDB.FloatMember(
            name="az",
            bits=32,
            units="m/s^2",
        ),
    ],
    data_source=TM_SOURCE,
    short_description="Accelerometer data with x, y, z components",
)

gyroscope = MDB.AggregateParameter(
    system=rover,
    name="imu_gyroscope",
    members=[
        MDB.FloatMember(
            name="gx",
            bits=32,
            units="rad/s",
        ),
        MDB.FloatMember(
            name="gy",
            bits=32,
            units="rad/s",
        ),
        MDB.FloatMember(
            name="gz",
            bits=32,
            units="rad/s",
        ),
    ],
    data_source=TM_SOURCE,
    short_description="Gyroscope data with x, y, z components",
)


# Derived parameters: Yamcs computes them with an algorithm each time the source parameter updates
def add_degree_parameter(source: MDB.AggregateParameter, units: str) -> MDB.AggregateParameter:
    """Add <source>_deg: the members of `source` (in radians) converted to degrees."""
    members = [member.name for member in source.members]
    derived = MDB.AggregateParameter(
        system=rover,
        name=f"{source.name}_deg",
        members=[MDB.FloatMember(name=name, bits=32, units=units) for name in members],
        data_source=MDB.DataSource.DERIVED,
        short_description=f"{source.name} converted to {units}",
    )
    MDB.Algorithm(
        system=rover,
        name=f"{source.name}_to_deg",
        language="JavaScript",
        text=f"deg.value = {{{', '.join(f'{name}: {name}.value * 180 / Math.PI' for name in members)}}};",
        inputs=[
            MDB.InputParameter(MDB.ParameterMember(source, member), name=member.name, required=True)
            for member in source.members
        ],
        outputs=[MDB.OutputParameter(derived, name="deg")],
        short_description=f"Convert {source.name} from radians to {units}",
    )
    return derived


orientation_deg = add_degree_parameter(orientation, units="deg")
gyroscope_deg = add_degree_parameter(gyroscope, units="deg/s")

# Camera telemetry, one space system per rover camera with one child per image kind
# (cameras and paths from mdb/mission.yaml):
#   /Rover/camera/<camera>/<kind>/{number,name,url_storage,url_full,url_full_nginx}
#   /Rover/camera/<camera>/streaming/{<streaming telemetry fields>}   (rgba cameras)

KIND_DESCRIPTIONS = {"streaming": "streaming", "oncommand": "on-command", "depth": "depth"}


def subsystem_at(parent, path, short_description):
    """Subsystem of `parent` at the absolute MDB `path` (naming rule of mdb_utils.py)."""
    parent_path, name = path.rsplit("/", 1)
    if parent_path != parent.qualified_name:
        raise ValueError(f"{path} is not a direct child of {parent.qualified_name}")
    return MDB.Subsystem(parent, name, short_description=short_description)


def image_meta_parameter(system, field, captures):
    """Image metadata parameter `field` (IMAGE_META_FIELDS), e.g. captures="NavCam_left streaming"."""
    if field == "number":
        return MDB.IntegerParameter(
            system=system,
            name=field,
            signed=False,
            bits=32,
            data_source=MDB.DataSource.LOCAL,
            short_description=f"Sequence identifier for {captures} captures",
        )
    descriptions = {
        "name": f"Friendly name for the {captures} capture",
        "url_storage": f"Storage endpoint for {captures} captures",
        "url_full": f"External URL for {captures} captures",
        "url_full_nginx": f"NGINX reverse proxy URL for {captures} captures",
    }
    return MDB.StringParameter(
        system=system,
        name=field,
        data_source=MDB.DataSource.LOCAL,
        short_description=descriptions[field],
    )


def streaming_parameter(system, name, camera):
    """Streaming telemetry parameter of an rgba camera (mdb/mission.yaml streaming_fields)."""
    if name == "state":
        return MDB.EnumeratedParameter(
            system=system,
            name=name,
            choices=[
                (0, "OFF"),
                (1, "ON"),
            ],
            data_source=TM_SOURCE,
            short_description=f"{camera} streaming pipeline state",
        )
    # 0 is valid: OmniLRS sends the bandwidth from startup, and it stays 0 until the first frame is encoded.
    if name == "bandwidth":
        return MDB.IntegerParameter(
            system=system,
            name=name,
            signed=False,
            bits=32,
            data_source=TM_SOURCE,
            short_description=f"Rolling encoded H.264 bitrate of the {camera} stream",
            units="bit/s",
        )
    # Cumulative 16-bit counters: OmniLRS wraps them from 65535 back to 0 like hardware counters
    # (see transmit_camera_compression_info in OmniLRS).
    if name in ("packets_sent", "packets_lost"):
        return MDB.IntegerParameter(
            system=system,
            name=name,
            signed=False,
            bits=16,
            data_source=TM_SOURCE,
            short_description=f"Cumulative {camera} streaming {name.replace('_', ' ')}, wraps to 0 after 65535",
            units="counts",
        )
    if name == "decode_errors":
        return MDB.IntegerParameter(
            system=system,
            name=name,
            signed=False,
            bits=32,
            data_source=TM_SOURCE,
            short_description=f"Cumulative {camera} streaming H.264 decode errors",
            units="counts",
        )
    raise ValueError(f"no MDB definition for streaming telemetry field {name!r}")


meta_systems = {}  # meta_path -> space system
streaming_parameters = {}  # rgba camera name -> its streaming telemetry parameters, in streaming_fields order
for camera_name, camera_type in mission.cameras.items():
    camera_space_system = subsystem_at(
        camera_subsystem,
        camera_system(camera_name),
        short_description=f"{camera_name} camera ({camera_type})",
    )
    for kind in mission.camera_kinds(camera_name):
        captures = f"{camera_name} {KIND_DESCRIPTIONS[kind]}"
        path = meta_path(camera_name, kind)
        description = f"{captures} image metadata" + (" and stream telemetry" if kind == "streaming" else "")
        meta_systems[path] = subsystem_at(camera_space_system, path, short_description=description)
        for field in IMAGE_META_FIELDS:
            image_meta_parameter(meta_systems[path], field, captures)

    if camera_type == "rgba":
        streaming_parameters[camera_name] = []
        for field in mission.streaming_fields:
            path, name = streaming_param(camera_name, field).rsplit("/", 1)
            streaming_parameters[camera_name].append(streaming_parameter(meta_systems[path], name, camera_name))

# Camera APXS image metadata
images_apxs_url_storage = MDB.StringParameter(
    system=images_apxs_subsystem,
    name="url_storage",
    data_source=MDB.DataSource.LOCAL,
    short_description="Storage endpoint for APXS captures",
)

images_apxs_url_full = MDB.StringParameter(
    system=images_apxs_subsystem,
    name="url_full",
    data_source=MDB.DataSource.LOCAL,
    short_description="External URL for APXS captures",
)

images_apxs_url_full_nginx = MDB.StringParameter(
    system=images_apxs_subsystem,
    name="url_full_nginx",
    data_source=MDB.DataSource.LOCAL,
    short_description="NGINX reverse proxy URL for APXS captures",
)

images_apxs_number = MDB.IntegerParameter(
    system=images_apxs_subsystem,
    name="number",
    signed=False,
    bits=32,
    data_source=MDB.DataSource.LOCAL,
    short_description="Sequence identifier for APXS captures",
)

images_apxs_name = MDB.StringParameter(
    system=images_apxs_subsystem,
    name="name",
    data_source=MDB.DataSource.LOCAL,
    short_description="Friendly name for the APXS capture",
)

# Motors
motor_current = MDB.ArrayParameter(
    system=rover,
    name="motor_current",
    data_type=MDB.FloatDataType(bits=32, units="A", minimum=0.0),
    length=6,
    data_source=TM_SOURCE,
    short_description="Array of motor current readings for the six wheels",
)

motor_encoder = MDB.ArrayParameter(
    system=rover,
    name="motor_encoder",
    data_type=MDB.IntegerDataType(signed=False, bits=16, minimum=0, maximum=1024, units="counts"),
    length=6,
    data_source=TM_SOURCE,
    short_description="Array of motor encoder positions for the six wheels",
)

# Radio
radio_rssi = MDB.IntegerParameter(
    system=rover,
    name="radio_rssi",
    signed=True,
    bits=32,
    data_source=TM_SOURCE,
    short_description="Radio signal strength indicator",
    units="dBm",
)

# Thermal
temperature_front = MDB.FloatParameter(
    system=rover,
    name="temperature_front",
    bits=32,
    minimum=-273.15,
    data_source=TM_SOURCE,
    short_description="Front temperature in Celsius",
    units="C",
)

temperature_back = MDB.FloatParameter(
    system=rover,
    name="temperature_back",
    bits=32,
    minimum=-273.15,
    data_source=TM_SOURCE,
    short_description="Back temperature in Celsius",
    units="C",
)

temperature_left = MDB.FloatParameter(
    system=rover,
    name="temperature_left",
    bits=32,
    minimum=-273.15,
    data_source=TM_SOURCE,
    short_description="Left temperature in Celsius",
    units="C",
)

temperature_right = MDB.FloatParameter(
    system=rover,
    name="temperature_right",
    bits=32,
    minimum=-273.15,
    data_source=TM_SOURCE,
    short_description="Right temperature in Celsius",
    units="C",
)

temperature_top = MDB.FloatParameter(
    system=rover,
    name="temperature_top",
    bits=32,
    minimum=-273.15,
    data_source=TM_SOURCE,
    short_description="Top temperature in Celsius",
    units="C",
)

temperature_bottom = MDB.FloatParameter(
    system=rover,
    name="temperature_bottom",
    bits=32,
    minimum=-273.15,
    data_source=TM_SOURCE,
    short_description="Bottom temperature in Celsius",
    units="C",
)

temperature_elec_box = MDB.FloatParameter(
    system=rover,
    name="temperature_elec_box",
    bits=32,
    minimum=-273.15,
    data_source=TM_SOURCE,
    short_description="Electronics box temperature in Celsius",
    units="C",
)

# Power
battery_voltage = MDB.FloatParameter(
    system=rover,
    name="battery_voltage",
    bits=32,
    minimum=0.0,
    data_source=TM_SOURCE,
    short_description="Battery voltage",
    units="V",
)

battery_charge = MDB.IntegerParameter(
    system=rover,
    name="battery_charge",
    signed=False,
    bits=8,
    minimum=0,
    maximum=100,
    data_source=TM_SOURCE,
    short_description="Battery charge percentage",
    units="%",
)

total_current_in = MDB.FloatParameter(
    system=rover,
    name="total_current_in",
    bits=32,
    minimum=0.0,
    data_source=TM_SOURCE,
    short_description="Total current flowing into the system",
    units="A",
)

total_current_out = MDB.FloatParameter(
    system=rover,
    name="total_current_out",
    bits=32,
    minimum=0.0,
    data_source=TM_SOURCE,
    short_description="Total current flowing out of the system",
    units="A",
)

current_draw_obc = MDB.FloatParameter(
    system=rover,
    name="current_draw_obc",
    bits=32,
    minimum=0.0,
    data_source=TM_SOURCE,
    short_description="Current consumed by On-Board Computer",
    units="A",
)

current_draw_motor_controller = MDB.FloatParameter(
    system=rover,
    name="current_draw_motor_controller",
    bits=32,
    minimum=0.0,
    data_source=TM_SOURCE,
    short_description="Current consumed by Motor Controller",
    units="A",
)

current_draw_neutron_spectrometer = MDB.FloatParameter(
    system=rover,
    name="current_draw_neutron_spectrometer",
    bits=32,
    minimum=0.0,
    data_source=TM_SOURCE,
    short_description="Current consumed by Neutron Spectrometer",
    units="A",
)

current_draw_apxs = MDB.FloatParameter(
    system=rover,
    name="current_draw_apxs",
    bits=32,
    minimum=0.0,
    data_source=TM_SOURCE,
    short_description="Current consumed by Alpha Particle X-ray Spectrometer",
    units="A",
)

current_draw_camera = MDB.FloatParameter(
    system=rover,
    name="current_draw_camera",
    bits=32,
    minimum=0.0,
    data_source=TM_SOURCE,
    short_description="Current consumed by Camera system",
    units="A",
)

current_draw_radio = MDB.FloatParameter(
    system=rover,
    name="current_draw_radio",
    bits=32,
    minimum=0.0,
    data_source=TM_SOURCE,
    short_description="Current consumed by Radio system",
    units="A",
)

current_draw_eps = MDB.FloatParameter(
    system=rover,
    name="current_draw_eps",
    bits=32,
    minimum=0.0,
    data_source=TM_SOURCE,
    short_description="Current consumed by Electric Power System",
    units="A",
)

#####################################
#### TM data link: CCSDS packets ####
#####################################
# OmniLRS sends the rover TM as CCSDS Space Packets (CCSDS 133.0-B) over UDP to the udp-in link
# (etc/yamcs.workshop.yaml, CfsPacketPreprocessor). Every packet is big-endian:
#   primary header    6 bytes   version 0, type TM, secondary header flag 1, APID; standalone sequence flags,
#                               14-bit source sequence count per APID; packet data length (total length - 7)
#   secondary header  6 bytes   generation time: uint32 seconds + uint16 1/65536 s since 1970-01-01 UTC
#   user data                   the parameters of the packet container below, in order, with their encodings
# OmniLRS reads these containers from the server MDB at startup and encodes the packets from them, so this section is
# the single definition of the packet layout. A packet is only sent once all its parameters have a value.

# APIDs (apids.tm, apids.streaming_tm) and expected time between two packets (tm_rate): mdb/mission.yaml


def add_encoding(data_type):
    """Give `data_type` (a parameter, a member or an array element type) and all its members a big-endian encoding
    of its own size: integers and floats as their bits, enumerations as uint8."""
    if isinstance(data_type, MDB.AggregateDataType):
        for member in data_type.members:
            add_encoding(member)
    elif isinstance(data_type, MDB.ArrayDataType):
        add_encoding(data_type.data_type)
    elif isinstance(data_type, MDB.IntegerDataType):
        scheme = MDB.IntegerEncodingScheme.TWOS_COMPLEMENT if data_type.signed else MDB.IntegerEncodingScheme.UNSIGNED
        data_type.encoding = MDB.IntegerEncoding(bits=data_type.bits, scheme=scheme)
    elif isinstance(data_type, MDB.FloatDataType):
        data_type.encoding = MDB.FloatEncoding(bits=data_type.bits)
    elif isinstance(data_type, MDB.EnumeratedDataType):
        data_type.encoding = MDB.uint8_t
    else:
        raise ValueError(f"no TM encoding for {data_type.__class__.__name__}")


if not args.tm_local:
    ccsds = MDB.ccsds.add_ccsds_header(rover)

    tm_time_seconds = MDB.IntegerParameter(
        system=rover,
        name="ccsds_time_seconds",
        signed=False,
        bits=32,
        encoding=MDB.uint32_t,
        units="s",
        short_description="Packet generation time: seconds since 1970-01-01 UTC",
    )
    tm_time_subseconds = MDB.IntegerParameter(
        system=rover,
        name="ccsds_time_subseconds",
        signed=False,
        bits=16,
        encoding=MDB.uint16_t,
        short_description="Packet generation time: fraction of a second, in units of 1/65536 s",
    )
    tm_packet = MDB.Container(
        system=rover,
        name="tm_packet",
        base=ccsds.tm_container,
        abstract=True,
        entries=[MDB.ParameterEntry(tm_time_seconds), MDB.ParameterEntry(tm_time_subseconds)],
        bits=8 * 12,
        short_description="OmniLRS rover TM packet: CCSDS primary header and 6-byte generation time",
    )

    def tm_container(name, apid, parameters, short_description, rate=mission.tm_rate):
        for parameter in parameters:
            add_encoding(parameter)
        return MDB.Container(
            system=rover,
            name=name,
            base=tm_packet,
            condition=MDB.eq(ccsds.tm_apid, apid),
            entries=[MDB.ParameterEntry(parameter) for parameter in parameters],
            rate=rate,
            short_description=f"{short_description} (APID {apid})",
        )

    tm_container(
        "tm_hk",
        mission.tm_apids["tm_hk"],
        [
            obc_state,
            obc_cpu_usage,
            obc_ram_usage,
            obc_disk_usage,
            obc_uptime,
            go_nogo,
            solar_panel_state,
            radio_rssi,
        ],
        "Housekeeping: OBC, mission status, solar panel, radio",
    )
    tm_container(
        "tm_power",
        mission.tm_apids["tm_power"],
        [
            battery_charge,
            battery_voltage,
            total_current_in,
            total_current_out,
            current_draw_obc,
            current_draw_motor_controller,
            current_draw_neutron_spectrometer,
            current_draw_apxs,
            current_draw_camera,
            current_draw_radio,
            current_draw_eps,
        ],
        "Power",
    )
    tm_container(
        "tm_thermal",
        mission.tm_apids["tm_thermal"],
        [
            temperature_front,
            temperature_back,
            temperature_left,
            temperature_right,
            temperature_top,
            temperature_bottom,
            temperature_elec_box,
        ],
        "Thermal",
    )
    tm_container(
        "tm_nav",
        mission.tm_apids["tm_nav"],
        [pose_ground_truth, accelerometer, gyroscope, orientation],
        "Navigation: ground truth pose and IMU",
    )
    tm_container("tm_motors", mission.tm_apids["tm_motors"], [motor_current, motor_encoder], "Motors")
    # Only sent while the neutron spectrometer is on: no expected rate, its values do not expire
    tm_container("tm_neutron", mission.tm_apids["tm_neutron"], [neutron_counts], "Neutron spectrometer", rate=None)
    for camera_name, parameters in streaming_parameters.items():
        tm_container(
            f"tm_streaming_{camera_name}",
            mission.streaming_tm_apids[camera_name],
            parameters,
            f"{camera_name} streaming telemetry",
        )

    # Packets of the other links, declared here so that every APID of the rover is in the MDB: OmniLRS reads them
    # from the server at startup, as it does the TM packets. The realtime processor never decodes them (they arrive on
    # their own streams, imagery_realtime and cfdp_realtime_packets), so the containers only carry the APID condition.
    #   /Rover/datalink/imagery/<bucket>   one per image stream (imagery-in link, StreamingImageryService):
    #                                      CCSDS header, 8-byte imagery header (image number, fragment index,
    #                                      fragment count), then the fragment
    #   /Rover/datalink/cfdp               CFDP PDUs (cfdp-in link, CfdpService): CCSDS header, then one PDU
    datalink_subsystem = MDB.Subsystem(rover, "datalink", short_description="APIDs of the imagery and CFDP links")
    imagery_subsystem = MDB.Subsystem(datalink_subsystem, "imagery", short_description="Streaming image packets")
    for apid, bucket, _ in mission.image_streams():
        MDB.Container(
            system=imagery_subsystem,
            name=bucket,
            base=tm_packet,
            condition=MDB.eq(ccsds.tm_apid, apid),
            short_description=f"Streaming image fragments of bucket {bucket} (APID {apid})",
        )
    MDB.Container(
        system=datalink_subsystem,
        name="cfdp",
        base=tm_packet,
        condition=MDB.eq(ccsds.tm_apid, mission.cfdp_apid),
        short_description=f"CFDP PDUs of the image file transfers (APID {mission.cfdp_apid})",
    )

######################
#### Telecommands ####
######################

# System-level commands (deployments, reboot, go/nogo)

# Solar panel
deploy_arg = MDB.EnumeratedArgument(
    name="deployment",
    choices=[(0, "STOW"), (1, "DEPLOY")],
    short_description="Deployment action",
    encoding=MDB.IntegerEncoding(bits=8, scheme=MDB.IntegerEncodingScheme.UNSIGNED)
)

deploy_solar_panel = MDB.Command(
    system=system_subsystem,
    name="deploy_solar_panel",
    arguments=[deploy_arg],
    entries=[
        MDB.FixedValueEntry(
            name="command_name",
            binary=b"deploy_solar_panel",
            short_description="Command name identifier",
        ),
        MDB.ArgumentEntry(
            argument=deploy_arg,
            short_description="Deployment action argument",
        ),
    ],
    short_description="Deploy the solar panel",
)

# Reboot
reboot_mode_arg = MDB.EnumeratedArgument(
    name="reboot_mode",
    choices=[(0, "SOFT"), (1, "HARD"), (2, "SAFE_MODE")],
    short_description="Reboot mode",
    encoding=MDB.IntegerEncoding(bits=8, scheme=MDB.IntegerEncodingScheme.UNSIGNED)
)

reboot_rover = MDB.Command(
    system=system_subsystem,
    name="reboot_rover",
    arguments=[reboot_mode_arg],
    entries=[
        MDB.FixedValueEntry(
            name="command_name",
            binary=b"reboot_rover",
            short_description="Command name identifier",
        ),
        MDB.ArgumentEntry(
            argument=reboot_mode_arg,
            short_description="Reboot mode argument",
        ),
    ],
    short_description="Reboot the rover on-board computer",
)

# Deploy from lander
deploy_from_lander = MDB.Command(
    system=system_subsystem,
    name="deploy_from_lander",
    arguments=[],
    entries=[
        MDB.FixedValueEntry(
            name="command_name",
            binary=b"deploy_from_lander",
            short_description="Command name identifier",
        )
    ],
    short_description="Deploy rover from lander platform",
)

# GO/NOGO decision
go_nogo_decision_arg = MDB.EnumeratedArgument(
    name="decision",
    choices=[(0, "NOGO"), (1, "GO")],
    short_description="GO/NOGO decision",
    encoding=MDB.IntegerEncoding(bits=8, scheme=MDB.IntegerEncodingScheme.UNSIGNED)
)

go_nogo_command = MDB.Command(
    system=system_subsystem,
    name="go_nogo_command",
    arguments=[go_nogo_decision_arg],
    entries=[
        MDB.FixedValueEntry(
            name="command_name",
            binary=b"go_nogo_command",
            short_description="Command name identifier",
        ),
        MDB.ArgumentEntry(
            argument=go_nogo_decision_arg,
            short_description="GO/NOGO decision argument",
        ),
    ],
    short_description="GO/NOGO decision",
)


# Motor commands

linear_velocity_arg = MDB.FloatArgument(
    name="linear_velocity",
    bits=32,
    units="m/s",
    short_description="Linear velocity",
    encoding=MDB.FloatEncoding(bits=32)
)

distance_arg = MDB.FloatArgument(
    name="distance",
    bits=32,
    units="m",
    short_description="Distance to travel",
    encoding=MDB.FloatEncoding(bits=32)
)

drive_straight = MDB.Command(
    system=motor_subsystem,
    name="drive_straight",
    arguments=[linear_velocity_arg, distance_arg],
    entries=[
        MDB.FixedValueEntry(
            name="command_name",
            binary=b"drive_straight",
            short_description="Command name identifier",
        ),
        MDB.ArgumentEntry(
            argument=linear_velocity_arg,
            short_description="Linear velocity argument",
        ),
        MDB.ArgumentEntry(
            argument=distance_arg,
            short_description="Distance argument",
        ),
    ],
    short_description="Drive the rover straight",
)

angular_velocity_arg = MDB.FloatArgument(
    name="angular_velocity",
    bits=32,
    units="deg/s",
    short_description="Angular velocity",
    encoding=MDB.FloatEncoding(bits=32)
)

angle_arg = MDB.FloatArgument(
    name="angle",
    bits=32,
    units="deg",
    short_description="Angle to turn",
    encoding=MDB.FloatEncoding(bits=32)
)

drive_turn = MDB.Command(
    system=motor_subsystem,
    name="drive_turn",
    arguments=[angular_velocity_arg, angle_arg],
    entries=[
        MDB.FixedValueEntry(
            name="command_name",
            binary=b"drive_turn",
            short_description="Command name identifier",
        ),
        MDB.ArgumentEntry(
            argument=angular_velocity_arg,
            short_description="Angular velocity argument",
        ),
        MDB.ArgumentEntry(
            argument=angle_arg,
            short_description="Angle argument",
        ),
    ],
    short_description="Drive the rover with spot turn",
)

# Camera commands


def camera_name_argument(command_name):
    """camera_name argument: the rover cameras whose type matches the command (mission.cameras_for_command)."""
    labels = mission.cameras_for_command(command_name)
    if not labels:
        camera_type = CAMERA_COMMAND_TYPE[command_name]
        raise ValueError(f"{command_name}: no camera of type {camera_type!r} in mdb/mission.yaml")
    return MDB.EnumeratedArgument(
        name=CAMERA_NAME_ARG,
        choices=list(enumerate(labels)),
        short_description=f"Camera ({CAMERA_COMMAND_TYPE[command_name]} cameras of the robot)",
        encoding=MDB.IntegerEncoding(bits=8, scheme=MDB.IntegerEncodingScheme.UNSIGNED)
    )


camera_streaming_camera_arg = camera_name_argument("camera_streaming")

camera_streaming_arg = MDB.EnumeratedArgument(
    name="action",
    choices=[(0, "STOP"), (1, "START")],
    short_description="Camera streaming action",
    encoding=MDB.IntegerEncoding(bits=8, scheme=MDB.IntegerEncodingScheme.UNSIGNED)
)

camera_streaming = MDB.Command(
    system=camera_subsystem,
    name="camera_streaming",
    arguments=[camera_streaming_camera_arg, camera_streaming_arg],
    entries=[
        MDB.FixedValueEntry(
            name="command_name",
            binary=b"camera_streaming",
            short_description="Command name identifier",
        ),
        MDB.ArgumentEntry(
            argument=camera_streaming_camera_arg,
            short_description="Camera name argument",
        ),
        MDB.ArgumentEntry(
            argument=camera_streaming_arg,
            short_description="Camera action argument",
        ),
    ],
    short_description="Start or stop camera streaming",
)

camera_capture_high_camera_arg = camera_name_argument("camera_capture_high")

camera_capture_high = MDB.Command(
    system=camera_subsystem,
    name="camera_capture_high",
    arguments=[camera_capture_high_camera_arg],
    entries=[
        MDB.FixedValueEntry(
            name="command_name",
            binary=b"camera_capture_high",  # Command name as bytes
            short_description="Command name identifier",
        ),
        MDB.ArgumentEntry(
            argument=camera_capture_high_camera_arg,
            short_description="Camera name argument",
        ),
    ],
    short_description="Capture a high-resolution image",
)

camera_capture_depth_camera_arg = camera_name_argument("camera_capture_depth")

camera_capture_depth = MDB.Command(
    system=camera_subsystem,
    name="camera_capture_depth",
    arguments=[camera_capture_depth_camera_arg],
    entries=[
        MDB.FixedValueEntry(
            name="command_name",
            binary=b"camera_capture_depth",  # Command name as bytes
            short_description="Command name identifier",
        ),
        MDB.ArgumentEntry(
            argument=camera_capture_depth_camera_arg,
            short_description="Camera name argument",
        ),
    ],
    short_description="Capture a depth image",
)

# Camera streaming compression parameters of one rgba camera (defaults: camera_compression in pragyaan-controller.yaml)

bitrate_arg = MDB.IntegerArgument(
    name="bitrate",
    signed=False,
    bits=32,
    minimum=1000,
    units="bit/s",
    short_description="Target bitrate, used only when crf is not set",
    encoding=MDB.IntegerEncoding(bits=32, scheme=MDB.IntegerEncodingScheme.UNSIGNED),
)

crf_arg = MDB.IntegerArgument(
    name="crf",
    signed=True,
    bits=8,
    minimum=-1,
    maximum=51,
    short_description="Constant rate factor 0-51 (lower is higher quality), -1 to use the bitrate instead",
    encoding=MDB.IntegerEncoding(bits=8, scheme=MDB.IntegerEncodingScheme.TWOS_COMPLEMENT),
)

keyframe_interval_arg = MDB.IntegerArgument(
    name="keyframe_interval",
    signed=False,
    bits=8,
    minimum=1,
    maximum=255,
    units="frames",
    short_description="Number of frames between keyframes",
    encoding=MDB.IntegerEncoding(bits=8, scheme=MDB.IntegerEncodingScheme.UNSIGNED),
)

max_payload_size_arg = MDB.IntegerArgument(
    name="max_payload_size",
    signed=False,
    bits=16,
    minimum=1,
    maximum=65535,
    units="bytes",
    short_description="Maximum payload size of one transport packet",
    encoding=MDB.IntegerEncoding(bits=16, scheme=MDB.IntegerEncodingScheme.UNSIGNED),
)

# TODO: add a maximum; a huge window makes OmniLRS raise OverflowError when sizing its per-frame buffer.
# The 0.0 minimum is exclusive (0 is rejected), but the Yamcs web UI displays it as inclusive: [0, +inf).
bandwidth_window_seconds_arg = MDB.FloatArgument(
    name="bandwidth_window_seconds",
    bits=32,
    minimum=0.0,
    minimum_inclusive=False,
    units="s",
    short_description="Duration of the rolling bandwidth measurement window",
    encoding=MDB.FloatEncoding(bits=32),
)

set_camera_streaming_params_camera_arg = camera_name_argument("set_camera_streaming_params")

set_camera_streaming_params = MDB.Command(
    system=camera_subsystem,
    name="set_camera_streaming_params",
    arguments=[
        set_camera_streaming_params_camera_arg,
        bitrate_arg,
        crf_arg,
        keyframe_interval_arg,
        max_payload_size_arg,
        bandwidth_window_seconds_arg,
    ],
    entries=[
        MDB.FixedValueEntry(
            name="command_name",
            binary=b"set_camera_streaming_params",
            short_description="Command name identifier",
        ),
        MDB.ArgumentEntry(
            argument=set_camera_streaming_params_camera_arg,
            short_description="Camera name argument",
        ),
        MDB.ArgumentEntry(
            argument=bitrate_arg,
            short_description="Bitrate argument",
        ),
        MDB.ArgumentEntry(
            argument=crf_arg,
            short_description="CRF argument",
        ),
        MDB.ArgumentEntry(
            argument=keyframe_interval_arg,
            short_description="Keyframe interval argument",
        ),
        MDB.ArgumentEntry(
            argument=max_payload_size_arg,
            short_description="Maximum payload size argument",
        ),
        MDB.ArgumentEntry(
            argument=bandwidth_window_seconds_arg,
            short_description="Bandwidth window argument",
        ),
    ],
    short_description="Set the streaming compression parameters of a camera",
)

# Camera settings: single config file path argument
config_path_arg = MDB.StringArgument(
    name="config_path",
    short_description="Path to the configuration file",
    encoding=MDB.StringEncoding()
)

change_camera_settings = MDB.Command(
    system=camera_subsystem,
    name="change_camera_settings",
    arguments=[config_path_arg],
    entries=[
        MDB.FixedValueEntry(
            name="command_name",
            binary=b"change_camera_settings",
            short_description="Command name identifier",
        ),
        MDB.ArgumentEntry(
            argument=config_path_arg,
            short_description="Configuration file path argument",
        ),
    ],
    short_description="Change the camera settings with a config file",
)

# Payload commands

payload_config_path_arg = MDB.StringArgument(
    name="config_path",
    short_description="Path to the configuration file",
    encoding=MDB.StringEncoding()
)

change_payload_settings = MDB.Command(
    system=payload_subsystem,
    name="change_payload_settings",
    arguments=[payload_config_path_arg],
    entries=[
        MDB.FixedValueEntry(
            name="command_name",
            binary=b"change_payload_settings",
            short_description="Command name identifier",
        ),
        MDB.ArgumentEntry(
            argument=payload_config_path_arg,
            short_description="Configuration file path argument",
        ),
    ],
    short_description="Change the payload settings with a config file",
)

payload_capture_apxs = MDB.Command(
    system=payload_subsystem,
    name="payload_capture_apxs",
    arguments=[],
    entries=[
        MDB.FixedValueEntry(
            name="command_name",
            binary=b"payload_capture_apxs",
            short_description="Command name identifier",
        )
    ],
    short_description="Capture an Alpha Particle X-ray Spectroscopy measurement",
)

# Power commands

subsystem_id_arg = MDB.EnumeratedArgument(
    name="subsystem_id",
    choices=[
        (0, "CAMERA"),
        (1, "MOTOR_CONTROLLER"),
        (2, "NEUTRON_SPECTROMETER"),
        (3, "APXS"),
        (4, "RADIO"),
    ],
    short_description="Subsystem identifier",
    encoding=MDB.IntegerEncoding(bits=8, scheme=MDB.IntegerEncodingScheme.UNSIGNED)
)

power_state_arg = MDB.EnumeratedArgument(
    name="power_state",
    choices=[(0, "OFF"), (1, "ON")],
    short_description="Power state",
    encoding=MDB.IntegerEncoding(bits=8, scheme=MDB.IntegerEncodingScheme.UNSIGNED)
)

power_electronics = MDB.Command(
    system=power_subsystem,
    name="power_electronics",
    arguments=[subsystem_id_arg, power_state_arg],
    entries=[
        MDB.FixedValueEntry(
            name="command_name",
            binary=b"power_electronics",
            short_description="Command name identifier",
        ),
        MDB.ArgumentEntry(
            argument=subsystem_id_arg,
            short_description="Subsystem ID argument",
        ),
        MDB.ArgumentEntry(
            argument=power_state_arg,
            short_description="Power state argument",
        ),
    ],
    short_description="Power on/off electronics subsystems",
)

# ==================================
# Generate the Mission Database XML
# ==================================
# Emit an XML that conforms to XTCE
# print(rover.dumps())

write_mdb(rover, "rover")

# ==================================
# Image buckets (etc/yamcs.yaml)
# ==================================
# Every image bucket of mdb/mission.yaml: the cameras' buckets, then the other ones
write_image_buckets(list(mission.image_buckets()), prefix=BUCKET_PREFIX)

# ==================================
# Imagery services and CFDP link (etc/yamcs.workshop.yaml)
# ==================================
# OmniLRS sends the streaming images as CCSDS packets on the imagery-in link, one APID per stream
# (apids.image_streams of mdb/mission.yaml): the StreamingImageryService stores them in the stream's bucket. It sends
# every other image as a file over CFDP: the CfdpService stores it in its bucket. Both services then set the image
# metadata parameters of the bucket, with the URLs of mdb/mission.yaml.
write_streaming_imagery(mission.image_streams(), url_full=mission.url_full, url_full_nginx=mission.url_full_nginx)
write_cfdp_imagery(
    list(mission.cfdp_buckets().items()), url_full=mission.url_full, url_full_nginx=mission.url_full_nginx
)
# APID of the TC Space Packets carrying the CFDP PDUs back to OmniLRS
write_link_args("cfdp-out", {"apid": mission.cfdp_apid})
write_cfdp_stream_filter(mission.cfdp_apid)
