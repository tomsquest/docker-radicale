import shlex
import subprocess

import pytest
import testinfra


@pytest.fixture(scope="session")
def host():
    subprocess.check_call(["docker", "build", "-t", "radicale-under-test", "."])
    docker_id = (
        subprocess.check_output(
            [
                "docker",
                "run",
                "-d",
                "--init",
                "--read-only",
                "--security-opt=no-new-privileges:true",
                # Not able to use cap-drop=all and make the container start
                # '--cap-drop', 'ALL',
                # '--cap-add', 'SYS_ADMIN',
                # '--cap-add', 'CHOWN',
                # '--cap-add', 'SETUID',
                # '--cap-add', 'SETGID',
                # '--cap-add', 'KILL',
                "--pids-limit",
                "50",
                "--memory",
                "256M",
                "radicale-under-test",
            ]
        )
        .decode()
        .strip()
    )

    yield testinfra.get_host("docker://" + docker_id)

    # teardown
    subprocess.check_call(["docker", "rm", "-f", docker_id])


def test_process(host):
    process = host.process.get(comm="radicale")
    assert process.pid != 1
    assert process.user == "radicale"
    assert process.group == "radicale"


def test_port(host):
    assert host.socket("tcp://0.0.0.0:5232").is_listening


def test_version(host):
    assert host.check_output("/venv/bin/radicale --version") == "3.9.3"


def test_user(host):
    user = "radicale"
    assert host.user(user).uid == 2999
    assert host.user(user).gid == 2999
    assert host.user(user).shell == "/bin/false"
    assert "radicale L " in host.check_output("passwd --status radicale")


def test_data_folder_writable(host):
    folder = "/data"
    assert host.file(folder).user == "radicale"
    assert host.file(folder).group == "radicale"
    assert host.file(folder).mode == 0o770


def curl(host, args):
    """Run curl inside the container, waiting for Radicale to accept connections."""
    return host.run(
        "curl --silent --show-error --fail --retry 10 --retry-connrefused --retry-delay 1 "
        + args
    )


def test_extras_importable(host):
    # pip only warns on an unknown extra, so a renamed/removed Radicale extra
    # would silently drop its dependency from the image.
    host.check_output(
        "/venv/bin/python -c 'import bcrypt, argon2, ldap3, requests, pika, cheroot'"
    )


def test_http_served_by_cheroot(host):
    response = curl(host, "--include http://localhost:5232/.web/")
    assert response.rc == 0, response.stderr
    assert response.stdout.startswith("HTTP/1.1 200")
    assert "Server: Cheroot/" in response.stdout


def test_caldav_round_trip(host):
    # [auth] type = none accepts any login, which gives a principal to write under
    base = "--user test:test http://localhost:5232/test"
    event = (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        "PRODID:-//docker-radicale//test//EN\r\n"
        "BEGIN:VEVENT\r\n"
        "UID:round-trip\r\n"
        "DTSTAMP:20260101T000000Z\r\n"
        "DTSTART:20260101T100000Z\r\n"
        "SUMMARY:Round trip\r\n"
        "END:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    )

    mkcalendar = curl(host, f"--request MKCALENDAR {base}/cal/")
    assert mkcalendar.rc == 0, mkcalendar.stderr

    put = host.run(
        f"printf %s {shlex.quote(event)} | curl --silent --show-error --fail "
        f"--request PUT --header 'Content-Type: text/calendar' --data-binary @- "
        f"{base}/cal/event.ics"
    )
    assert put.rc == 0, put.stderr

    get = curl(host, f"{base}/cal/event.ics")
    assert get.rc == 0, get.stderr
    assert "SUMMARY:Round trip" in get.stdout
