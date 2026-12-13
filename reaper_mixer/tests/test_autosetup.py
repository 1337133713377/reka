"""Configuration automatique du premier lancement (core/autosetup.py, ui/autoconfig_wizard.py).

Rien ici ne touche à Windows, à Internet ni à un vrai Voicemeeter : les téléchargements
passent par un serveur local, les installateurs et la signature sont remplacés par des faux.
Ce qui ne peut être vérifié que sur un vrai PC (UAC, installateurs de VB-Audio, liste pycaw,
redémarrage) n'est PAS couvert : voir NOUVEAUTES.md.
"""

import http.server
import threading
import zipfile
from types import SimpleNamespace

import pytest

from core import autosetup
from core.autosetup import Device, Devices


def endpoints(*items):
    return [SimpleNamespace(name=name, driver=driver) for name, driver in items]


# --------------------------------------------------------------- périphériques
def test_virtual_devices_are_never_offered():
    names = ["Microphone (Blue Yeti)", "CABLE Output (VB-Audio Virtual Cable)",
             "VoiceMeeter Output (VB-Audio VoiceMeeter VAIO)", "Casque (Arctis 7)",
             "VoiceMeeter Aux Input (VB-Audio VoiceMeeter AUX VAIO)", "CABLE-A Input (VB-Audio Cable A)"]
    kept = [d.name for d in autosetup.real_devices(Device(n) for n in names)]
    assert kept == ["Microphone (Blue Yeti)", "Casque (Arctis 7)"]


def test_pick_default_prefers_remembered_then_windows_default():
    devices = [Device("A"), Device("B", default=True), Device("C")]
    assert autosetup.pick_default(devices, "C").name == "C"
    assert autosetup.pick_default(devices, "disparu").name == "B"
    assert autosetup.pick_default(devices).name == "B"
    assert autosetup.pick_default([Device("A"), Device("C")]).name == "A"
    assert autosetup.pick_default([]) is None


def test_listing_without_windows_is_reported_unavailable():
    if autosetup.sys.platform == "win32":
        pytest.skip("Windows : liste réelle")
    assert autosetup.list_devices().available is False


# ------------------------------------------------------------ noms des boutons
def test_button_names_are_cleaned():
    assert autosetup.clean_button_name("  Casque\t\n ", "x") == "Casque"
    assert autosetup.clean_button_name("a\x00b", "x") == "a b"
    assert autosetup.clean_button_name("   ", "Monitor") == "Monitor"
    assert len(autosetup.clean_button_name("x" * 40, "y")) == autosetup.BUTTON_NAME_MAX
    assert autosetup.clean_button_name("12345678901 x", "y") == "12345678901"   # pas d'espace final


def test_duplicate_button_names_are_refused():
    assert autosetup.validate_button_names(["Casque", "Micro", "Discord", "OBS"]) is None
    message = autosetup.validate_button_names(["Casque", "casque", "Discord", "OBS"])
    assert message and "casque" in message.casefold()


def test_apply_button_names_changes_labels_only(cfg):
    before = [dict(route) for route in cfg["voicemeeter"]["routing"]]
    saved = autosetup.apply_button_names(cfg, ["Casque", "Micro", "Discord", "OBS"])
    assert saved == ["Casque", "Micro", "Discord", "OBS"]
    after = cfg["voicemeeter"]["routing"]
    assert [r["label"] for r in after] == saved
    assert [{k: v for k, v in r.items() if k != "label"} for r in after] == \
           [{k: v for k, v in r.items() if k != "label"} for r in before]
    assert autosetup.current_button_names(cfg) == saved


def test_apply_button_names_keeps_label_when_blank(cfg):
    autosetup.apply_button_names(cfg, ["", "Micro", "", ""])
    assert autosetup.current_button_names(cfg)[0] == autosetup.DEFAULT_BUTTON_NAMES[0]
    assert autosetup.current_button_names(cfg)[1] == "Micro"


def test_apply_button_names_without_routing_section():
    cfg = {"voicemeeter": {}}
    autosetup.apply_button_names(cfg, ["Casque", "Micro", "Discord", "OBS"])
    assert [r["bus"] for r in cfg["voicemeeter"]["routing"]] == ["A1", "B1", "B2", "A2"]


# --------------------------------------------------------- correspondance Voicemeeter
def test_match_endpoint_exact_and_driver_preference():
    pool = endpoints(("Micro (USB)", "mme"), ("Micro (USB)", "wdm"), ("Micro (USB)", "ks"))
    assert autosetup.match_endpoint("Micro (USB)", pool).driver == "wdm"
    assert autosetup.match_endpoint("micro  (usb)", pool).driver == "wdm"      # casse, espaces
    assert autosetup.match_endpoint("Autre", pool) is None
    assert autosetup.match_endpoint("", pool) is None


def test_match_endpoint_ignores_asio():
    assert autosetup.match_endpoint("Interface ASIO", endpoints(("Interface ASIO", "asio"))) is None


def test_match_endpoint_handles_mme_name_truncation():
    full = "Microphone (Realtek High Definition Audio)"
    truncated = full[:31]
    assert autosetup.match_endpoint(full, endpoints((truncated, "mme"))).name == truncated
    # et l'inverse : Windows donne un nom court, Voicemeeter un nom plus long
    assert autosetup.match_endpoint(truncated, endpoints((full, "wdm"))).name == full


def test_match_endpoint_does_not_confuse_short_prefixes():
    pool = endpoints(("Casque", "wdm"))
    assert autosetup.match_endpoint("Casque (Arctis 7)", pool) is None


def test_match_cable_input():
    pool = endpoints(("CABLE Output (VB-Audio Virtual Cable)", "wdm"),
                     ("CABLE Input (VB-Audio Virtual Cable)", "mme"),
                     ("CABLE Input (VB-Audio Virtual Cable)", "wdm"))
    assert autosetup.match_cable_input(pool).driver == "wdm"
    assert autosetup.match_cable_input(endpoints(("Casque", "wdm"))) is None


# ---------------------------------------------------------------- affectations
def report(inputs=(), outputs=()):
    return SimpleNamespace(inputs=endpoints(*inputs), outputs=endpoints(*outputs))


FULL_REPORT = dict(
    inputs=[("Microphone (Blue Yeti)", "wdm"), ("Microphone (Blue Yeti)", "mme")],
    outputs=[("Casque (Arctis 7)", "wdm"), ("CABLE Input (VB-Audio Virtual Cable)", "wdm")])


def test_plan_assignments_maps_mic_headphones_and_obs(cfg):
    autosetup.save_choices(cfg, mic="Microphone (Blue Yeti)", headphones="Casque (Arctis 7)",
                           obs_cable=True)
    plan, problems = autosetup.plan_assignments(cfg, report(**FULL_REPORT), ("A1", "A2"))
    assert problems == []
    got = {item.role: (item.kind, item.target, item.driver, item.name) for item in plan}
    assert got == {
        "micro": ("strip", 0, "wdm", "Microphone (Blue Yeti)"),
        "casque": ("bus", "A1", "wdm", "Casque (Arctis 7)"),
        "OBS": ("bus", "A2", "wdm", "CABLE Input (VB-Audio Virtual Cable)"),
    }


def test_plan_assignments_nothing_chosen_means_nothing_done(cfg):
    autosetup.save_choices(cfg, mic="", headphones="", obs_cable=False)
    assert autosetup.plan_assignments(cfg, report(**FULL_REPORT), ("A1", "A2")) == ([], [])


def test_plan_assignments_reports_missing_devices(cfg):
    autosetup.save_choices(cfg, mic="Micro fantôme", headphones="Casque fantôme", obs_cable=True)
    plan, problems = autosetup.plan_assignments(cfg, report(), ("A1", "A2"))
    assert plan == []
    assert len(problems) == 3
    assert any("Micro fantôme" in p for p in problems)
    assert any("CABLE" in p for p in problems)


def test_plan_assignments_skips_buses_the_edition_lacks(cfg):
    """Édition sans bus A2 (Banana a A1-A3 ; Voicemeeter simple n'a que A1) : pas d'erreur."""
    autosetup.save_choices(cfg, mic="", headphones="", obs_cable=True)
    assert autosetup.plan_assignments(cfg, report(**FULL_REPORT), ("A1",)) == ([], [])


def test_plan_assignments_obs_never_steals_the_headphone_bus(cfg):
    cfg["voicemeeter"]["routing"][3]["bus"] = "A1"
    autosetup.save_choices(cfg, mic="", headphones="Casque (Arctis 7)", obs_cable=True)
    plan, _ = autosetup.plan_assignments(cfg, report(**FULL_REPORT), ("A1", "A2"))
    assert [item.role for item in plan] == ["casque"]


def test_retry_does_not_redo_what_was_applied(cfg):
    """Un périphérique déjà branché n'est pas refait aux essais suivants : si l'utilisateur
    l'a changé à la main entre-temps, on ne défait pas son choix."""
    autosetup.save_choices(cfg, mic="Microphone (Blue Yeti)", headphones="Casque (Arctis 7)",
                           obs_cable=True)
    partial = report(inputs=FULL_REPORT["inputs"], outputs=[FULL_REPORT["outputs"][0]])
    plan, problems = autosetup.plan_assignments(cfg, partial, ("A1", "A2"))
    assert len(problems) == 1                              # VB-CABLE pas encore visible
    autosetup.finish_apply(cfg, problems, [item.role for item in plan])
    assert autosetup.has_pending(cfg)                      # on réessaiera

    again, problems = autosetup.plan_assignments(cfg, report(**FULL_REPORT), ("A1", "A2"))
    assert [item.role for item in again] == ["OBS"] and problems == []


# -------------------------------------------------------------------- état
def test_first_run_state_machine(cfg):
    cfg.pop("autoconfig", None)
    cfg["setup_done"] = False
    assert not autosetup.needs_first_run(cfg)              # rien tant que le premier lancement n'a pas commencé
    autosetup.begin_first_run(cfg)
    assert autosetup.needs_first_run(cfg)                  # fermé avant la fin : on reprend
    autosetup.finish(cfg)
    assert not autosetup.needs_first_run(cfg)


def test_existing_install_does_not_reopen_the_wizard(cfg):
    cfg.pop("autoconfig", None)
    cfg["setup_done"] = True
    autosetup.settle_existing_install(cfg)
    assert not autosetup.needs_first_run(cfg)
    assert autosetup.settings(cfg)["done"] is True


def test_settle_does_not_touch_an_unfinished_first_run(cfg):
    cfg["setup_done"] = True
    autosetup.begin_first_run(cfg)
    autosetup.settle_existing_install(cfg)
    assert autosetup.needs_first_run(cfg)


def test_skip_is_remembered(cfg):
    autosetup.begin_first_run(cfg)
    autosetup.finish(cfg, skipped=True)
    assert autosetup.settings(cfg)["skipped"] is True and not autosetup.needs_first_run(cfg)


def test_retries_stop_after_max_attempts(cfg):
    autosetup.save_choices(cfg, mic="x", headphones="", obs_cable=False)
    for _ in range(autosetup.MAX_APPLY_ATTEMPTS - 1):
        autosetup.finish_apply(cfg, ["manque"])
        assert autosetup.has_pending(cfg)
    autosetup.finish_apply(cfg, ["manque"])
    assert not autosetup.has_pending(cfg)


def test_pending_cleared_when_everything_applied(cfg):
    autosetup.save_choices(cfg, mic="x", headphones="", obs_cable=False)
    autosetup.finish_apply(cfg, [], ["micro"])
    assert not autosetup.has_pending(cfg)


def test_autoconfig_state_stays_on_this_pc(cfg):
    """Choix de micro et de casque propres au PC : jamais exportés avec la config."""
    from core import backup

    autosetup.save_choices(cfg, mic="Mon micro", headphones="Mon casque", obs_cable=True)
    autosetup.finish(cfg)
    exported = backup.portable_config(cfg).get("autoconfig", {})
    assert not set(exported) & {"mic", "headphones", "obs_cable", "done", "skipped", "pending",
                                "attempts", "applied"}
    assert autosetup.settings(cfg)["mic"] == "Mon micro"           # la config en mémoire est intacte


# -------------------------------------------------------------- téléchargement
def test_resolve_urls_prefers_page_links_newest_first_and_https():
    pkg = autosetup.PACKAGES["vbcable"]
    page = ('<a href="http://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack43.zip">old</a>'
            '<a href="https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack99.zip">new</a>'
            '<a href="https://evil.example/Download_CABLE/VBCABLE_Driver_Pack100.zip">x</a>'
            '<a href="https://download.vb-audio.com/Other/readme.zip">y</a>')
    urls = autosetup.resolve_download_urls(pkg, fetch=lambda _url: page)
    assert urls[0] == "https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack99.zip"
    assert urls[1] == "https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack43.zip"
    assert all(url.startswith("https://download.vb-audio.com/") for url in urls)
    assert set(pkg.fallback_urls) <= set(urls)


def test_resolve_urls_falls_back_when_page_is_unreadable():
    def offline(_url):
        raise OSError("hors ligne")

    pkg = autosetup.PACKAGES["potato"]
    assert autosetup.resolve_download_urls(pkg, fetch=offline) == list(pkg.fallback_urls)


def test_every_package_points_at_vb_audio_over_https():
    for pkg in autosetup.PACKAGES.values():
        assert pkg.page_url.startswith("https://vb-audio.com/")
        assert pkg.fallback_urls and all(
            url.startswith("https://download.vb-audio.com/") for url in pkg.fallback_urls)


def test_vm_package_follows_edition():
    assert autosetup.voicemeeter_package("banana").key == "banana"
    assert autosetup.voicemeeter_package("POTATO").key == "potato"
    assert autosetup.voicemeeter_package("inconnu").key == "potato"


class _Server:
    """Serveur HTTP local qui sert des octets fixes (ou lentement, pour tester l'annulation)."""

    def __init__(self, payload: bytes, slow: bool = False):
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):                              # noqa: N802
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                for start in range(0, len(payload), 1024):
                    self.wfile.write(payload[start:start + 1024])
                    self.wfile.flush()
                    if outer.slow:
                        threading.Event().wait(0.05)

            def log_message(self, *_args):
                pass

        self.slow = slow
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/f.zip"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def serve():
    servers = []

    def make(payload, slow=False):
        servers.append(_Server(payload, slow))
        return servers[-1].url

    yield make
    for server in servers:
        server.close()


def make_zip(path, files):
    with zipfile.ZipFile(path, "w") as bundle:
        for name, data in files.items():
            bundle.writestr(name, data)
    return path


def test_download_writes_file_and_reports_progress(serve, tmp_path):
    payload = b"PK" + b"x" * 5000
    seen = []
    dest = autosetup.download_file(serve(payload), tmp_path / "out" / "f.zip",
                                   lambda got, total: seen.append((got, total)))
    assert dest.read_bytes() == payload
    assert seen[-1] == (len(payload), len(payload))
    assert not list((tmp_path / "out").glob("*.part"))


def test_download_refuses_something_that_is_not_an_installer(serve, tmp_path):
    with pytest.raises(autosetup.AutoSetupError):
        autosetup.download_file(serve(b"<html>Not found</html>"), tmp_path / "f.zip")
    assert not (tmp_path / "f.zip").exists() and not list(tmp_path.glob("*.part"))


def test_download_can_be_cancelled(serve, tmp_path):
    stop = threading.Event()
    stop.set()
    with pytest.raises(autosetup.Cancelled):
        autosetup.download_file(serve(b"PK" + b"x" * 4096, slow=True), tmp_path / "f.zip", cancel=stop)
    assert not list(tmp_path.glob("f.zip*"))


def test_download_size_limit(serve, tmp_path, monkeypatch):
    monkeypatch.setattr(autosetup, "MAX_DOWNLOAD_BYTES", 1000)
    with pytest.raises(autosetup.AutoSetupError):
        autosetup.download_file(serve(b"PK" + b"x" * 5000), tmp_path / "f.zip")
    assert not list(tmp_path.glob("f.zip*"))


def test_extract_zip_and_find_installer(tmp_path):
    archive = make_zip(tmp_path / "a.zip", {"pack/VBCABLE_Setup.exe": b"MZ", "pack/VBCABLE_Setup_x64.exe": b"MZ",
                                            "pack/readme.txt": b"x"})
    root = autosetup.extract_zip(archive, tmp_path / "out")
    patterns = autosetup.PACKAGES["vbcable"].installer_patterns
    assert autosetup.find_installer(root, patterns).name == "VBCABLE_Setup_x64.exe"
    assert autosetup.find_installer(root, ("nope*.exe",)) is None


def test_find_installer_falls_back_to_any_setup_exe(tmp_path):
    """Le nom exact de l'exécutable dans les archives Voicemeeter n'a pas pu être vérifié."""
    (tmp_path / "VoicemeeterSetup.exe").write_bytes(b"MZ")
    for key in ("potato", "banana"):
        found = autosetup.find_installer(tmp_path, autosetup.PACKAGES[key].installer_patterns)
        assert found is not None and found.name == "VoicemeeterSetup.exe"


def test_extract_zip_refuses_paths_that_escape(tmp_path):
    archive = make_zip(tmp_path / "evil.zip", {"../../escaped.txt": b"x"})
    with pytest.raises(autosetup.AutoSetupError):
        autosetup.extract_zip(archive, tmp_path / "out")
    assert not (tmp_path / "escaped.txt").exists()


def test_extract_zip_rejects_garbage(tmp_path):
    (tmp_path / "bad.zip").write_bytes(b"PK not really")
    with pytest.raises(autosetup.AutoSetupError):
        autosetup.extract_zip(tmp_path / "bad.zip", tmp_path / "out")


# ------------------------------------------------------------------- signature
def test_signer_check():
    assert autosetup.is_vb_audio_signer("CN=VB-Audio Software, O=VB-Audio Software, C=FR")
    assert autosetup.is_vb_audio_signer('CN="Vincent Burel", L=Paris, C=FR')
    assert autosetup.is_vb_audio_signer("O=VB-Audio Software, CN=Autre nom")
    # le nom doit COMMENCER par VB-Audio : une simple mention ne suffit pas
    assert not autosetup.is_vb_audio_signer("CN=Not VB Audio Evil Ltd")
    assert not autosetup.is_vb_audio_signer("CN=Evil, O=Evil, OU=VB-Audio Software")
    assert not autosetup.is_vb_audio_signer("")
    assert not autosetup.is_vb_audio_signer("CN=Microsoft Corporation")


def test_signature_must_be_valid_and_from_vb_audio():
    assert autosetup.Signature("Valid", "CN=VB-Audio Software").trusted
    assert not autosetup.Signature("HashMismatch", "CN=VB-Audio Software").trusted
    assert not autosetup.Signature("NotSigned").trusted
    assert not autosetup.Signature("Valid", "CN=Someone Else").trusted
    assert not autosetup.Signature("Unavailable").trusted


def test_verify_signature_parses_powershell_output(tmp_path, monkeypatch):
    monkeypatch.setattr(autosetup.sys, "platform", "win32")
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return SimpleNamespace(stdout="Valid\r\nCN=VB-Audio Software, C=FR\r\n")

    signature = autosetup.verify_signature(tmp_path / "x.exe", run=fake_run)
    assert signature.trusted
    # le chemin passe par l'environnement, jamais dans la commande (pas d'injection)
    assert str(tmp_path / "x.exe") not in " ".join(calls[0][0])
    assert calls[0][1]["env"]["REKA_CHECK_FILE"] == str(tmp_path / "x.exe")


def test_verify_signature_failure_is_untrusted(tmp_path, monkeypatch):
    monkeypatch.setattr(autosetup.sys, "platform", "win32")

    def broken(*_a, **_k):
        raise OSError("powershell absent")

    assert autosetup.verify_signature(tmp_path / "x.exe", run=broken).trusted is False
    empty = lambda *_a, **_k: SimpleNamespace(stdout="")        # noqa: E731
    assert autosetup.verify_signature(tmp_path / "x.exe", run=empty).trusted is False


def test_elevation_is_windows_only(tmp_path):
    if autosetup.sys.platform == "win32":
        pytest.skip("Windows : lancerait un vrai installateur")
    with pytest.raises(autosetup.AutoSetupError):
        autosetup.run_elevated(tmp_path / "x.exe")


# ---------------------------------------------------------------- installation
@pytest.fixture
def archive_server(serve, tmp_path, monkeypatch):
    """Un « paquet VB-CABLE » servi en local, à la place de download.vb-audio.com."""
    pack = make_zip(tmp_path / "pack.zip", {"VBCABLE_Setup_x64.exe": b"MZfake"})
    url = serve(pack.read_bytes())
    monkeypatch.setattr(autosetup, "resolve_download_urls", lambda _pkg, fetch=None: [url])
    return url


@pytest.fixture
def launched(monkeypatch):
    """Remplace la signature et le lancement en administrateur ; garde la trace des appels."""
    state = SimpleNamespace(calls=[], signature=autosetup.Signature("Valid", "CN=VB-Audio Software"),
                            code=0, error=None)

    def fake_elevated(path, args="", **kwargs):
        state.calls.append((path.name, args, kwargs))
        if state.error:
            raise state.error
        return state.code

    monkeypatch.setattr(autosetup, "verify_signature", lambda _path: state.signature)
    monkeypatch.setattr(autosetup, "run_elevated", fake_elevated)
    return state


def test_install_downloads_verifies_then_runs_elevated(archive_server, launched, tmp_path):
    messages = []
    outcome = autosetup.install_package(autosetup.PACKAGES["vbcable"], tmp_path / "work",
                                        progress=lambda text, pct=None: messages.append(text))
    assert outcome.ok and outcome.reboot
    name, args, kwargs = launched.calls[0]
    assert name == "VBCABLE_Setup_x64.exe" and args == "-i -h"
    assert kwargs["hidden"] is False            # la fenêtre n'est jamais masquée
    assert any("Vérification" in m for m in messages)


def test_install_never_launches_an_unverified_installer(archive_server, launched, tmp_path):
    launched.signature = autosetup.Signature("NotSigned")
    outcome = autosetup.install_package(autosetup.PACKAGES["vbcable"], tmp_path / "work")
    assert not outcome.ok and outcome.unverified and not launched.calls
    assert outcome.page_url                      # de quoi installer à la main


def test_install_can_proceed_on_explicit_user_consent(archive_server, launched, tmp_path):
    launched.signature = autosetup.Signature("Unavailable")
    outcome = autosetup.install_package(autosetup.PACKAGES["vbcable"], tmp_path / "work",
                                        allow_unverified=True)
    assert outcome.ok and len(launched.calls) == 1


def test_install_reports_refused_elevation(archive_server, launched, tmp_path):
    launched.error = autosetup.ElevationDenied("non")
    outcome = autosetup.install_package(autosetup.PACKAGES["vbcable"], tmp_path / "work")
    assert not outcome.ok and "administrateur" in outcome.message


def test_install_cancel_propagates(archive_server, launched, tmp_path):
    launched.error = autosetup.Cancelled()
    with pytest.raises(autosetup.Cancelled):
        autosetup.install_package(autosetup.PACKAGES["vbcable"], tmp_path / "work")


def test_install_failure_code_is_a_failure_unless_detected(archive_server, launched, tmp_path):
    launched.code = 5
    assert not autosetup.install_package(autosetup.PACKAGES["vbcable"], tmp_path / "w1").ok
    assert autosetup.install_package(autosetup.PACKAGES["vbcable"], tmp_path / "w2",
                                     detect=lambda: True).ok


def test_install_without_connection(launched, tmp_path, monkeypatch):
    monkeypatch.setattr(autosetup, "resolve_download_urls",
                        lambda _pkg, fetch=None: ["http://127.0.0.1:9/nothing.zip"])
    outcome = autosetup.install_package(autosetup.PACKAGES["vbcable"], tmp_path / "work")
    assert not outcome.ok and "Internet" in outcome.message and not launched.calls


def test_install_with_archive_lacking_the_installer(serve, launched, tmp_path, monkeypatch):
    pack = make_zip(tmp_path / "empty.zip", {"readme.txt": b"x"})
    monkeypatch.setattr(autosetup, "resolve_download_urls",
                        lambda _pkg, fetch=None: [serve(pack.read_bytes())])
    outcome = autosetup.install_package(autosetup.PACKAGES["vbcable"], tmp_path / "work")
    assert not outcome.ok and not launched.calls


def test_second_attempt_reuses_the_extracted_installer(archive_server, launched, tmp_path, monkeypatch):
    work = tmp_path / "work"
    autosetup.install_package(autosetup.PACKAGES["vbcable"], work)
    monkeypatch.setattr(autosetup, "resolve_download_urls",
                        lambda *_a, **_k: pytest.fail("ne doit pas retélécharger"))
    assert autosetup.install_package(autosetup.PACKAGES["vbcable"], work).ok


def test_resume_command_targets_this_program():
    command = autosetup.resume_command()
    assert command.startswith('"') and autosetup.sys.executable in command


def test_reboot_helpers_are_windows_only():
    if autosetup.sys.platform == "win32":
        pytest.skip("Windows : redémarrerait le PC")
    assert autosetup.register_resume_after_reboot() is False
    assert autosetup.reboot_now() is False


# ----------------------------------------------- branchement dans la console (démo)
def test_device_autoapply_plugs_devices_into_voicemeeter(qapp, cfg):
    from core.demo import DEMO_INPUTS, DEMO_OUTPUTS, DemoVoicemeeter
    from main import DeviceAutoApply

    vm = DemoVoicemeeter(cfg)
    mic, headphones = DEMO_INPUTS[1].name, DEMO_OUTPUTS[1].name
    autosetup.save_choices(cfg, mic=mic, headphones=headphones, obs_cable=False)
    applier = DeviceAutoApply(cfg, vm)
    finished = []
    applier.finished.connect(finished.append)
    assert applier.start() is True
    assert finished == [[]]
    assert vm._strip_devices[0] == mic and vm._bus_devices["A1"] == headphones
    assert not autosetup.has_pending(cfg)
    assert sorted(autosetup.settings(cfg)["applied"]) == ["casque", "micro"]


def test_device_autoapply_keeps_retrying_for_a_missing_device(qapp, cfg):
    from core.demo import DemoVoicemeeter
    from main import DeviceAutoApply

    vm = DemoVoicemeeter(cfg)
    autosetup.save_choices(cfg, mic="Micro débranché", headphones="", obs_cable=False)
    applier = DeviceAutoApply(cfg, vm)
    finished = []
    applier.finished.connect(finished.append)
    applier.start()
    assert len(finished) == 1 and len(finished[0]) == 1
    assert autosetup.has_pending(cfg)                       # nouvel essai au prochain démarrage
    assert vm._strip_devices[0] != "Micro débranché"


def test_device_autoapply_does_nothing_without_choices(qapp, cfg):
    from core.demo import DemoVoicemeeter
    from main import DeviceAutoApply

    assert DeviceAutoApply(cfg, DemoVoicemeeter(cfg)).start() is False


def test_device_autoapply_handles_only_one_report(qapp, cfg):
    from core.demo import DEMO_INPUTS, DemoVoicemeeter
    from main import DeviceAutoApply

    vm = DemoVoicemeeter(cfg)
    autosetup.save_choices(cfg, mic=DEMO_INPUTS[1].name, headphones="", obs_cable=False)
    applier = DeviceAutoApply(cfg, vm)
    finished = []
    applier.finished.connect(finished.append)
    applier.start()
    vm.request_devices()                                    # une 2e réponse : ignorée
    assert len(finished) == 1


# --------------------------------------------------------------------- assistant
FAKE = Devices(
    inputs=(Device("Microphone (Blue Yeti)", "in1", True), Device("Réseau de microphones", "in2"),
            Device("CABLE Output (VB-Audio Virtual Cable)", "in3")),
    outputs=(Device("Casque (Arctis 7)", "out1", True), Device("Haut-parleurs (Realtek)", "out2"),
             Device("CABLE Input (VB-Audio Virtual Cable)", "out3")))


def make_wizard(cfg, *, first_run=True, installed=None, devices=FAKE):
    from ui.autoconfig_wizard import AutoConfigWizard

    state = installed or {"voicemeeter": True, "vbcable": True}
    return AutoConfigWizard(cfg, first_run=first_run, devices=devices, installed=lambda: dict(state))


def combo_texts(combo):
    return [combo.itemText(i) for i in range(combo.count())]


def test_wizard_lists_only_real_devices_and_preselects_windows_defaults(qapp, cfg):
    wizard = make_wizard(cfg)
    wizard._go(1)
    assert not any(autosetup.is_virtual_device(text) for text in
                   combo_texts(wizard.mic_combo) + combo_texts(wizard.headphone_combo))
    assert wizard.mic_combo.currentData() == "Microphone (Blue Yeti)"
    assert wizard.headphone_combo.currentData() == "Casque (Arctis 7)"
    assert wizard.cable_check.isEnabled() and wizard.cable_check.isChecked()


def test_wizard_saves_choices_and_names(qapp, cfg):
    wizard = make_wizard(cfg)
    wizard._go(1)
    wizard.headphone_combo.setCurrentIndex(wizard.headphone_combo.findData("Haut-parleurs (Realtek)"))
    wizard._go(2)
    wizard.simple_names_button.click()
    wizard.accept()
    assert wizard.outcome == wizard.FINISHED
    assert autosetup.current_button_names(cfg) == list(autosetup.SIMPLE_BUTTON_NAMES)
    state = autosetup.settings(cfg)
    assert (state["mic"], state["headphones"], state["obs_cable"], state["pending"], state["done"]) == \
           ("Microphone (Blue Yeti)", "Haut-parleurs (Realtek)", True, True, True)


def test_wizard_keep_choice_changes_nothing(qapp, cfg):
    wizard = make_wizard(cfg)
    wizard._go(1)
    for combo in (wizard.mic_combo, wizard.headphone_combo):
        combo.setCurrentIndex(combo.count() - 1)            # « Ne pas modifier »
    wizard.cable_check.setChecked(False)
    wizard.accept()
    assert not autosetup.has_pending(cfg)
    assert autosetup.plan_assignments(cfg, report(**FULL_REPORT), ("A1", "A2")) == ([], [])


def test_wizard_refuses_duplicate_names_and_stays_open(qapp, cfg):
    wizard = make_wizard(cfg)
    wizard._go(2)
    wizard.name_edits[0].setText("Micro")
    wizard.name_edits[1].setText("micro")
    wizard.accept()
    assert wizard.outcome is None and wizard.names_error.text()
    assert autosetup.current_button_names(cfg)[0] == "Monitor"      # rien n'a été écrit
    assert not autosetup.settings(cfg).get("done")


def test_wizard_names_limited_in_length(qapp, cfg):
    wizard = make_wizard(cfg)
    wizard._go(2)
    wizard.name_edits[0].setText("x" * 40)
    assert len(wizard.name_edits[0].text()) == autosetup.BUTTON_NAME_MAX
    assert wizard.preview.names()[0] == "x" * autosetup.BUTTON_NAME_MAX


def test_wizard_skip_on_first_run_is_remembered(qapp, cfg):
    autosetup.begin_first_run(cfg)
    wizard = make_wizard(cfg, first_run=True)
    wizard.skip()
    assert wizard.outcome == wizard.SKIPPED
    assert autosetup.settings(cfg)["skipped"] is True and not autosetup.needs_first_run(cfg)
    assert autosetup.current_button_names(cfg) == list(autosetup.DEFAULT_BUTTON_NAMES)


def test_wizard_cancel_from_settings_leaves_state_alone(qapp, cfg):
    cfg.pop("autoconfig", None)
    wizard = make_wizard(cfg, first_run=False)
    wizard.reject()
    assert wizard.outcome == wizard.SKIPPED and "done" not in autosetup.settings(cfg)


def test_wizard_without_cable_disables_the_obs_option(qapp, cfg):
    outputs_without_cable = Devices(inputs=FAKE.inputs, outputs=FAKE.outputs[:2])
    wizard = make_wizard(cfg, installed={"voicemeeter": True, "vbcable": False},
                         devices=outputs_without_cable)
    wizard._go(1)
    assert not wizard.cable_check.isEnabled() and not wizard.cable_check.isChecked()
    wizard.accept()
    assert autosetup.settings(cfg)["obs_cable"] is False


def test_wizard_flags_missing_software(qapp, cfg):
    wizard = make_wizard(cfg, installed={"voicemeeter": False, "vbcable": False})
    assert wizard.install_button.isVisibleTo(wizard)
    assert "Voicemeeter" in wizard.install_warning.text()


def test_wizard_without_device_list_still_completes(qapp, cfg):
    wizard = make_wizard(cfg, devices=Devices(available=False))
    wizard._go(1)
    assert wizard.devices_warning.text()
    wizard.accept()
    state = autosetup.settings(cfg)
    assert wizard.outcome == wizard.FINISHED and state["mic"] == "" and state["headphones"] == ""
