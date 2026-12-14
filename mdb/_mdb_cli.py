import os

from ruamel.yaml import YAML

HERE = os.path.dirname(os.path.abspath(__file__))
YAMCS_YAML = os.path.abspath(f"{HERE}/../yamcs-server/src/main/yamcs/etc/yamcs.yaml")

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


def write_streaming_imagery(streams: list[tuple[str, int, str, str]], url_full: str, url_full_nginx: str) -> None:
    """Set the image streams (source, APID, bucket, metadata space system) and URL bases of the
    StreamingImageryService in etc/yamcs.workshop.yaml."""
    streams_args = [{"apid": apid, "bucket": bucket, "parameterPath": path} for _, apid, bucket, path in streams]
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
