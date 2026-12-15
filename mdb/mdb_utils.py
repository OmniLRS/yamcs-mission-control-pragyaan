"""Helpers of the generators (mdb/generate_mdb_*.py) and the image mocks (tmtc_mock/images):

- load_mission(): the mission definition of mdb/mission.yaml, checked, with the naming rule of the camera paths and
  buckets;
- write_*(): write the MDB XML and the generated parts of etc/yamcs.yaml and etc/yamcs.workshop.yaml.
"""

import os
import re
from dataclasses import dataclass

from ruamel.yaml import YAML

HERE = os.path.dirname(os.path.abspath(__file__))
MISSION_YAML = os.path.join(HERE, "mission.yaml")
YAMCS_YAML = os.path.abspath(f"{HERE}/../yamcs-server/src/main/yamcs/etc/yamcs.yaml")

# ==================================
# Mission definition (mdb/mission.yaml)
# ==================================
# Naming rule of the camera paths and buckets:
#   /Rover/camera/<camera>/<kind>/{number,name,url_storage,url_full,url_full_nginx}
#   /Rover/camera/<camera>/streaming/{<streaming_fields>}   (rgba cameras)
#   bucket images_<camera>_<kind>
CAMERA_ROOT = "/Rover/camera"
BUCKET_PREFIX = "images_"
KINDS_BY_TYPE = {"rgba": ("streaming", "oncommand"), "depth": ("depth",)}
IMAGE_META_FIELDS = ("number", "name", "url_storage", "url_full", "url_full_nginx")
# Camera commands: command name -> camera type its camera_name argument accepts
CAMERA_COMMAND_TYPE = {
    "camera_capture_high": "rgba",
    "camera_streaming": "rgba",
    "set_camera_streaming_params": "rgba",
    "camera_capture_depth": "depth",
}
CAMERA_NAME_ARG = "camera_name"
MAX_APID = (1 << 11) - 1


@dataclass(frozen=True)
class Mission:
    """The content of mdb/mission.yaml (see its comments), and the names derived from it."""

    cameras: dict[str, str]  # camera name -> type
    streaming_fields: tuple[str, ...]
    other_image_buckets: dict[str, str]  # bucket -> metadata space system
    tm_apids: dict[str, int]  # TM packet -> APID
    streaming_tm_apids: dict[str, int]  # rgba camera -> APID of its streaming telemetry packet
    image_stream_apids: dict[str, int]  # bucket -> APID of its image stream
    cfdp_apid: int
    tm_rate: float  # expected seconds between two TM packets
    url_full: str
    url_full_nginx: str

    def camera_kinds(self, camera: str) -> tuple[str, ...]:
        return KINDS_BY_TYPE[self.cameras[camera]]

    def cameras_of_type(self, camera_type: str) -> list[str]:
        return [name for name, type_ in self.cameras.items() if type_ == camera_type]

    def cameras_for_command(self, command: str) -> list[str]:
        """Values of the camera_name argument of a camera command."""
        return self.cameras_of_type(CAMERA_COMMAND_TYPE[command])

    def image_buckets(self) -> dict[str, str]:
        """bucket -> metadata space system of every image bucket: the cameras', then the other ones."""
        buckets = {
            bucket_name(cam, kind): meta_path(cam, kind) for cam in self.cameras for kind in self.camera_kinds(cam)
        }
        buckets.update(self.other_image_buckets)
        return buckets

    def image_streams(self) -> list[tuple[int, str, str]]:
        """(APID, bucket, metadata space system) of every image stream."""
        buckets = self.image_buckets()
        return [(apid, bucket, buckets[bucket]) for bucket, apid in self.image_stream_apids.items()]

    def cfdp_buckets(self) -> dict[str, str]:
        """bucket -> metadata space system of every image bucket received over CFDP (the non-streaming ones)."""
        return {bucket: path for bucket, path in self.image_buckets().items() if bucket not in self.image_stream_apids}

    def problems(self) -> list[str]:
        """What contradicts itself in the definition (empty if nothing)."""
        problems = [
            f"camera {name}: unknown type {type_!r}"
            for name, type_ in self.cameras.items()
            if type_ not in KINDS_BY_TYPE
        ]
        if problems:
            return problems
        rgba = self.cameras_of_type("rgba")
        if set(self.streaming_tm_apids) != set(rgba):
            problems.append(f"apids.streaming_tm must list exactly the rgba cameras {rgba}")
        buckets = self.image_buckets()
        problems += [
            f"apids.image_streams: {bucket} is not an image bucket"
            for bucket in self.image_stream_apids
            if bucket not in buckets
        ]
        problems += [
            f"apids.image_streams: no APID for the streaming images of {cam}"
            for cam in rgba
            if bucket_name(cam, "streaming") not in self.image_stream_apids
        ]
        users = (
            [(f"TM packet {n}", a) for n, a in self.tm_apids.items()]
            + [(f"streaming TM of {n}", a) for n, a in self.streaming_tm_apids.items()]
            + [(f"image stream {n}", a) for n, a in self.image_stream_apids.items()]
            + [("CFDP", self.cfdp_apid)]
        )
        seen = {}
        for user, apid in users:
            if not 0 <= apid <= MAX_APID:
                problems.append(f"{user}: APID {apid} is not an 11-bit value")
            if apid in seen:
                problems.append(f"{user} and {seen[apid]} have the same APID {apid}")
            seen.setdefault(apid, user)
        return problems


def camera_system(camera: str) -> str:
    return f"{CAMERA_ROOT}/{camera}"


def meta_path(camera: str, kind: str) -> str:
    return f"{camera_system(camera)}/{kind}"


def streaming_param(camera: str, field: str) -> str:
    return f"{meta_path(camera, 'streaming')}/{field}"


def bucket_name(camera: str, kind: str) -> str:
    return f"{BUCKET_PREFIX}{camera}_{kind}"


def load_mission(path: str = MISSION_YAML) -> Mission:
    """Read mdb/mission.yaml; raise ValueError if it contradicts itself."""
    with open(path, encoding="utf-8") as f:
        conf = YAML(typ="safe").load(f)
    apids = conf["apids"]
    mission = Mission(
        cameras=dict(conf["cameras"]),
        streaming_fields=tuple(conf["streaming_fields"]),
        other_image_buckets=dict(conf["other_image_buckets"]),
        tm_apids=dict(apids["tm"]),
        streaming_tm_apids=dict(apids["streaming_tm"]),
        image_stream_apids=dict(apids["image_streams"]),
        cfdp_apid=apids["cfdp"],
        tm_rate=float(conf["tm_rate"]),
        url_full=conf["urls"]["full"],
        url_full_nginx=conf["urls"]["full_nginx"],
    )
    problems = mission.problems()
    if problems:
        raise ValueError(f"{path}:\n  " + "\n  ".join(problems))
    return mission


# ==================================
# Writers
# ==================================

# Image buckets are filesystem buckets: one directory of PNG files per bucket, under this directory. Relative paths
# are resolved from where Yamcs runs (target/yamcs), so like dataDir in yamcs.yaml it is removed by `mvn clean`;
# set an absolute path to keep the images.
IMAGE_BUCKETS_DIR = "images"
# Limits sized to keep every image of a mission (the Yamcs default is 100 MB and 1000 objects per bucket).
# Streaming alone is about 1 GB per camera per hour.
IMAGE_BUCKET_MAX_SIZE = 100 * 1024**3  # bytes
IMAGE_BUCKET_MAX_OBJECTS = 1_000_000


def write_mdb(system, name: str) -> None:
    """Write the MDB XML to yamcs-server/src/main/yamcs/mdb/<name>.xml, where Yamcs loads it at instance start."""
    output_path = os.path.abspath(f"{HERE}/../yamcs-server/src/main/yamcs/mdb/{name}.xml")
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(output_path, "wt") as f:
        system.dump(f)
    print(f"Wrote {name}.xml MDB for Yamcs Ground Segment to {output_path}")


YAMCS_INSTANCE_YAML = os.path.abspath(f"{HERE}/../yamcs-server/src/main/yamcs/etc/yamcs.workshop.yaml")
STREAMING_IMAGERY_SERVICE = "imagery.StreamingImageryService"
CFDP_IMAGERY_SERVICE = "imagery.CfdpImageryService"


def _round_trip_yaml() -> YAML:
    yaml = YAML()
    yaml.preserve_quotes = True
    yaml.indent(mapping=2, sequence=4, offset=2)
    yaml.width = 120
    return yaml


def _update_service_args(service_class: str, args: dict) -> None:
    """Set `args` in the args of the (only) service of class service_class in etc/yamcs.workshop.yaml. The rest of
    the file and its comments are kept (round-trip yaml)."""
    yaml = _round_trip_yaml()
    with open(YAMCS_INSTANCE_YAML, encoding="utf-8") as f:
        config = yaml.load(f)
    services = [s for s in config["services"] if s["class"] == service_class]
    if len(services) != 1:
        raise ValueError(f"{YAMCS_INSTANCE_YAML} needs exactly one {service_class} service")
    services[0]["args"].update(args)
    with open(YAMCS_INSTANCE_YAML, "w", encoding="utf-8") as f:
        yaml.dump(config, f)


CFDP_STREAMS_SQL = os.path.abspath(f"{HERE}/../yamcs-server/src/main/yamcs/etc/cfdp_streams.sql")
CFDP_FILTER = re.compile(r"where extract_ushort\(packet, 0\) = \d+")


def write_cfdp_stream_filter(apid: int) -> None:
    """Set the CFDP APID in the filter of the cfdp_pdu_in stream of etc/cfdp_streams.sql: the first 2 bytes of the
    packet are version 0, type TM, secondary header flag 1 and the APID."""
    with open(CFDP_STREAMS_SQL, encoding="utf-8") as f:
        sql = f.read()
    sql, found = CFDP_FILTER.subn(f"where extract_ushort(packet, 0) = {0x0800 | apid}", sql)
    if found != 1:
        raise ValueError(f"{CFDP_STREAMS_SQL} needs exactly one 'where extract_ushort(packet, 0) = <number>'")
    with open(CFDP_STREAMS_SQL, "w", encoding="utf-8") as f:
        f.write(sql)
    print(f"Wrote the CFDP APID {apid} into the cfdp_pdu_in filter of {CFDP_STREAMS_SQL}")


def write_link_args(link_name: str, args: dict) -> None:
    """Set `args` in the data link `link_name` of etc/yamcs.workshop.yaml (round-trip yaml, comments kept)."""
    yaml = _round_trip_yaml()
    with open(YAMCS_INSTANCE_YAML, encoding="utf-8") as f:
        config = yaml.load(f)
    links = [link for link in config["dataLinks"] if link["name"] == link_name]
    if len(links) != 1:
        raise ValueError(f"{YAMCS_INSTANCE_YAML} needs exactly one data link named {link_name}")
    links[0].update(args)
    with open(YAMCS_INSTANCE_YAML, "w", encoding="utf-8") as f:
        yaml.dump(config, f)
    print(f"Wrote {', '.join(args)} of the {link_name} link to {YAMCS_INSTANCE_YAML}")


def write_streaming_imagery(streams: list[tuple[int, str, str]], url_full: str, url_full_nginx: str) -> None:
    """Set the image streams (APID, bucket, metadata space system) and URL bases of the StreamingImageryService in
    etc/yamcs.workshop.yaml."""
    streams_args = [{"apid": apid, "bucket": bucket, "parameterPath": path} for apid, bucket, path in streams]
    _update_service_args(
        STREAMING_IMAGERY_SERVICE, {"urlFull": url_full, "urlFullNginx": url_full_nginx, "streams": streams_args}
    )
    print(f"Wrote {len(streams)} streaming imagery streams to {YAMCS_INSTANCE_YAML}")


def write_cfdp_imagery(buckets: list[tuple[str, str]], url_full: str, url_full_nginx: str) -> None:
    """Set the buckets (bucket, metadata space system) of the images received over CFDP and the URL bases of the
    CfdpImageryService in etc/yamcs.workshop.yaml."""
    buckets_args = [{"bucket": bucket, "parameterPath": path} for bucket, path in buckets]
    _update_service_args(
        CFDP_IMAGERY_SERVICE, {"urlFull": url_full, "urlFullNginx": url_full_nginx, "buckets": buckets_args}
    )
    print(f"Wrote {len(buckets)} CFDP image buckets to {YAMCS_INSTANCE_YAML}")


def write_image_buckets(bucket_names: list[str], prefix: str) -> None:
    """Replace the image buckets (names starting with prefix) of the `buckets` list in etc/yamcs.yaml.

    Other buckets (e.g. stacks) and the comments of the file are kept (round-trip yaml).
    """
    yaml = _round_trip_yaml()
    with open(YAMCS_YAML, encoding="utf-8") as f:
        config = yaml.load(f)
    buckets = config["buckets"]
    for i in reversed(range(len(buckets))):
        if str(buckets[i]["name"]).startswith(prefix):
            del buckets[i]
    for name in bucket_names:
        buckets.append(
            {
                "name": name,
                "path": f"{IMAGE_BUCKETS_DIR}/{name}",
                "maxSize": IMAGE_BUCKET_MAX_SIZE,
                "maxObjects": IMAGE_BUCKET_MAX_OBJECTS,
            }
        )
    with open(YAMCS_YAML, "w", encoding="utf-8") as f:
        yaml.dump(config, f)
    print(f"Wrote {len(bucket_names)} image buckets to {YAMCS_YAML}")
