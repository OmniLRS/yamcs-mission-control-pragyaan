import yamcs.pymdb as MDB

from _mdb_cli import write_mdb

admin_system = MDB.System("Admin")

camera_subsystem = MDB.Subsystem(
    admin_system,
    "camera",
    short_description="Administrative camera metadata",
)

images_monitoring_subsystem = MDB.Subsystem(
    camera_subsystem,
    "images_monitoring",
    short_description="Admin monitoring image metadata",
)

###################
#### Telemetry ####
###################

images_monitoring_url_storage = MDB.StringParameter(
    system=images_monitoring_subsystem,
    name="url_storage",
    data_source=MDB.DataSource.LOCAL,
    short_description="Storage endpoint for monitoring captures",
)

images_monitoring_url_full = MDB.StringParameter(
    system=images_monitoring_subsystem,
    name="url_full",
    data_source=MDB.DataSource.LOCAL,
    short_description="External URL for monitoring captures",
)

images_monitoring_url_full_nginx = MDB.StringParameter(
    system=images_monitoring_subsystem,
    name="url_full_nginx",
    data_source=MDB.DataSource.LOCAL,
    short_description="NGINX reverse proxy URL for monitoring captures",
)

images_monitoring_number = MDB.IntegerParameter(
    system=images_monitoring_subsystem,
    name="number",
    signed=False,
    bits=32,
    data_source=MDB.DataSource.LOCAL,
    short_description="Sequence identifier for monitoring captures",
)

images_monitoring_name = MDB.StringParameter(
    system=images_monitoring_subsystem,
    name="name",
    data_source=MDB.DataSource.LOCAL,
    short_description="Friendly name for the monitoring capture",
)

######################
#### Telecommands ####
######################

trigger_water_detection_arg = MDB.BooleanArgument(
    name="trigger_water_detection",
    default=True,
    short_description="True for water detection, False to reset",
    encoding=MDB.bool_t,
)

admin_water_detection = MDB.Command(
    system=admin_system,
    name="admin_water_detection",
    arguments=[trigger_water_detection_arg],
    entries=[
        MDB.FixedValueEntry(
            name="command_name",
            binary=b"admin_water_detection",
            short_description="Command name identifier",
        ),
        MDB.ArgumentEntry(
            argument=trigger_water_detection_arg,
            short_description="Water detection trigger flag",
        ),
    ],
    short_description="[ADMIN] Trigger water detection event (facilitator only)",
)

admin_inject_fault = MDB.Command(
    system=admin_system,
    name="admin_inject_fault",
    arguments=[],
    entries=[
        MDB.FixedValueEntry(
            name="command_name",
            binary=b"admin_inject_fault",
            short_description="Command name identifier",
        ),
    ],
    short_description="[ADMIN] Inject a system fault (facilitator only)",
)

teleport_x_arg = MDB.FloatArgument(
    name="x",
    bits=32,
    short_description="X offset from the lander along the world axis",
    units="m",
    encoding=MDB.FloatEncoding(bits=32),
)

teleport_y_arg = MDB.FloatArgument(
    name="y",
    bits=32,
    short_description="Y offset from the lander along the world axis",
    units="m",
    encoding=MDB.FloatEncoding(bits=32),
)

teleport_yaw_arg = MDB.FloatArgument(
    name="yaw",
    bits=32,
    minimum=-180.0,
    maximum=180.0,
    short_description="Heading about the world z axis, 0 along +x and positive counterclockwise",
    units="deg",
    encoding=MDB.FloatEncoding(bits=32),
)

admin_teleport_rover = MDB.Command(
    system=admin_system,
    name="admin_teleport_rover",
    arguments=[teleport_x_arg, teleport_y_arg, teleport_yaw_arg],
    entries=[
        MDB.FixedValueEntry(
            name="command_name",
            binary=b"admin_teleport_rover",
            short_description="Command name identifier",
        ),
        MDB.ArgumentEntry(
            argument=teleport_x_arg,
            short_description="X offset argument",
        ),
        MDB.ArgumentEntry(
            argument=teleport_y_arg,
            short_description="Y offset argument",
        ),
        MDB.ArgumentEntry(
            argument=teleport_yaw_arg,
            short_description="Yaw argument",
        ),
    ],
    short_description="[ADMIN] Teleport the rover; (0, 0) returns it to the starting pose (facilitator only)",
)

admin_reset_demo = MDB.Command(
    system=admin_system,
    name="admin_reset_demo",
    arguments=[],
    entries=[
        MDB.FixedValueEntry(
            name="command_name",
            binary=b"admin_reset_demo",
            short_description="Command name identifier",
        ),
    ],
    short_description="[ADMIN] Reset the Pragyaan demo and keep mission history (facilitator only)",
)

simulation_action_arg = MDB.EnumeratedArgument(
    name="action",
    choices=[(0, "PAUSE"), (1, "RESUME")],
    short_description="PAUSE freezes the simulation time, RESUME continues from where it was paused",
    encoding=MDB.IntegerEncoding(bits=8, scheme=MDB.IntegerEncodingScheme.UNSIGNED),
)

admin_control_simulation = MDB.Command(
    system=admin_system,
    name="admin_control_simulation",
    arguments=[simulation_action_arg],
    entries=[
        MDB.FixedValueEntry(
            name="command_name",
            binary=b"admin_control_simulation",
            short_description="Command name identifier",
        ),
        MDB.ArgumentEntry(
            argument=simulation_action_arg,
            short_description="Simulation action argument",
        ),
    ],
    short_description="[ADMIN] Pause or resume the simulation (facilitator only)",
)

battery_percentage_arg = MDB.IntegerArgument(
    name="battery_percentage",
    signed=False,
    bits=8,
    minimum=0,
    maximum=100,
    short_description="Target battery percentage",
    units="%",
    encoding=MDB.IntegerEncoding(bits=8, scheme=MDB.IntegerEncodingScheme.UNSIGNED),
)

admin_set_battery_percentage = MDB.Command(
    system=admin_system,
    name="admin_set_battery_percentage",
    arguments=[battery_percentage_arg],
    entries=[
        MDB.FixedValueEntry(
            name="command_name",
            binary=b"admin_set_battery_percentage",
            short_description="Command name identifier",
        ),
        MDB.ArgumentEntry(
            argument=battery_percentage_arg,
            short_description="Battery percentage argument",
        ),
    ],
    short_description="[ADMIN] Set battery percentage (facilitator only)",
)

# ==================================
# Generate the Mission Database XML
# ==================================

write_mdb(admin_system, "admin")
