"""scripts/release.py: die Prüfung vor dem Bau eines Releases (``--check``), soweit sie UPDATE_REPO betrifft.

Wo der Server nach neuen Versionen fragt, steht fest im Code (``UPDATE_REPO`` in server/stowly/config.py),
nicht im Image. Baut ein anderes Repository ein Release, etwa ein Fork, muss die Zeile dort dessen Namen
tragen. ``--check`` prüft das in GitHub Actions gegen ``GITHUB_REPOSITORY``.
"""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from stowly import __version__
from stowly import config as stowly_config

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "release.py"


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("release_script", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


release = load()
OWN = stowly_config.UPDATE_REPO
# Ein anderes Repository, wie es ein Fork hätte.
OTHER = "jemand-anderes/stowly"
IN_ACTIONS = {"GITHUB_ACTIONS": "true"}


def test_the_line_the_check_reads_is_the_one_the_server_uses() -> None:
    assert (
        release.CONFIG == ROOT / "server" / "stowly" / "config.py" == Path(stowly_config.__file__).resolve()
    )
    match = release._UPDATE_REPO_LINE.search(release.CONFIG.read_text("utf-8"))
    assert match is not None and match.group(1) == OWN
    assert OTHER.casefold() != OWN.casefold()


def test_outside_of_github_actions_there_is_nothing_to_compare() -> None:
    assert release.update_repo_problem({}) is None
    assert release.update_repo_problem({"GITHUB_REPOSITORY": OTHER}) is None
    assert release.update_repo_problem({"GITHUB_ACTIONS": "false", "GITHUB_REPOSITORY": OTHER}) is None


@pytest.mark.parametrize("repository", [OWN, OWN.lower(), OWN.upper()])
def test_the_own_repository_passes_however_it_is_written(repository: str) -> None:
    assert release.update_repo_problem({**IN_ACTIONS, "GITHUB_REPOSITORY": repository}) is None


def test_another_repository_fails_and_both_are_named_only_by_name() -> None:
    problem = release.update_repo_problem({**IN_ACTIONS, "GITHUB_REPOSITORY": OTHER})
    assert problem is not None
    assert problem.startswith("server/stowly/config.py: UPDATE_REPO nennt ein anderes Repository als ")
    assert (
        "GITHUB_REPOSITORY" in problem and OTHER not in problem and OWN.casefold() not in problem.casefold()
    )


def test_without_the_repository_of_the_run_the_check_fails() -> None:
    problem = release.update_repo_problem(IN_ACTIONS)
    assert problem == "GITHUB_REPOSITORY ist nicht gesetzt; UPDATE_REPO lässt sich nicht prüfen."
    assert release.update_repo_problem({**IN_ACTIONS, "GITHUB_REPOSITORY": " "}) == problem


def test_a_config_without_the_line_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Liest der Server das Repository einmal anders (aus der Umgebung, aus einer Datei), muss die Prüfung
    mitwachsen; bis dahin scheitert sie, statt nichts zu prüfen."""
    config = tmp_path / "server" / "stowly" / "config.py"
    config.parent.mkdir(parents=True)
    config.write_text('UPDATE_REPO = os.environ.get("STOWLY_UPDATE_REPO", "")\n', "utf-8")
    monkeypatch.setattr(release, "ROOT", tmp_path)
    monkeypatch.setattr(release, "CONFIG", config)
    assert release.update_repo_problem({**IN_ACTIONS, "GITHUB_REPOSITORY": OWN}) == (
        'server/stowly/config.py: Zeile UPDATE_REPO = "…" nicht gefunden.'
    )


def test_check_like_the_release_fails_for_another_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """``--check`` wie in release.yml: die Nummer an jeder Stelle und, in GitHub Actions, UPDATE_REPO. Was
    scheitert, steht dort als Annotation am Lauf."""
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(f"# Änderungen\n\n## {__version__}\n\n- etwas\n", "utf-8")
    monkeypatch.setattr(release, "CHANGELOG", changelog)
    monkeypatch.setattr(release, "found", lambda: {"server/stowly/__init__.py": __version__})
    for name in ("GITHUB_ACTIONS", "GITHUB_REPOSITORY"):
        monkeypatch.delenv(name, raising=False)
    assert release.main(["--check", __version__]) == 0
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_REPOSITORY", OWN.lower())
    assert release.main(["--check", f"v{__version__}"]) == 0
    assert capsys.readouterr() == ("", "")

    monkeypatch.setenv("GITHUB_REPOSITORY", OTHER)
    assert release.main(["--check", __version__]) == 1
    out = capsys.readouterr().out
    assert out.startswith("::error title=Release::server/stowly/config.py: UPDATE_REPO nennt ")
    assert out.count("\n") == 1 and OTHER not in out
    # Eine falsche Nummer und ein fremdes Repository: Beides steht da.
    monkeypatch.setattr(release, "found", lambda: {"web/package.json": "0.0.1"})
    assert release.main(["--check", __version__]) == 1
    shown = capsys.readouterr()
    assert shown.err == f"web/package.json: 0.0.1 statt {__version__}\n" and "UPDATE_REPO" in shown.out


def test_the_release_runs_the_check_before_it_builds() -> None:
    text = (ROOT / ".github" / "workflows" / "release.yml").read_text("utf-8")
    check = text.find('python3 scripts/release.py --check "$base"')
    assert 0 <= check < text.find("uses: docker/build-push-action@")
