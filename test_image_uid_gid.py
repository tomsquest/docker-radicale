import subprocess

import pytest
import testinfra

IMAGE = "radicale-under-test"


@pytest.fixture(scope="session")
def host():
    subprocess.check_call(["docker", "build", "-t", IMAGE, "."])
    docker_id = (
        subprocess.check_output(
            ["docker", "run", "-d", "-e", "UID=1234", "-e", "GID=5678", IMAGE]
        )
        .decode()
        .strip()
    )

    host = testinfra.get_host("docker://" + docker_id)
    # Wait for the entrypoint to finish (usermod, chown, su-exec)
    host.check_output(
        "curl --silent --fail --retry 10 --retry-connrefused --retry-delay 1 "
        "--output /dev/null http://localhost:5232/.web/"
    )

    yield host

    # teardown
    subprocess.check_call(["docker", "rm", "-f", docker_id])


def test_user_remapped(host):
    assert host.user("radicale").uid == 1234
    assert host.user("radicale").gid == 5678


def test_process_runs_with_remapped_ids(host):
    process = host.process.get(comm="radicale")
    # The owner of /proc/<pid> is the process' effective uid/gid
    assert host.check_output(f"stat -c '%u:%g' /proc/{process.pid}") == "1234:5678"


def test_data_folder_owned_by_remapped_ids(host):
    assert host.file("/data").uid == 1234
    assert host.file("/data").gid == 5678


def test_remap_refused_on_read_only_container():
    result = subprocess.run(
        ["docker", "run", "--rm", "--read-only", "-e", "UID=1234", IMAGE],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 1
    assert (
        "UID/GID can only be changed when not running the container with --read-only"
        in result.stdout
    )
