"""Testes do bundle do smoke test (preparar_smoke). Caminho explicito por causa do guard swe-kit."""
import json
import sys
import tarfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from preparar_smoke import montar_bundle  # noqa: E402

FAKE_VERIFICAR = """\
def _achar_raiz() -> Path:
    for pai in (p, *p.parents):
        if (pai / "config.py").exists():
            return pai
    raise RuntimeError("raiz do projeto (config.py) nao encontrada")

ROOT = _achar_raiz()
DADOS = ROOT / "experimentos" / "comum" / "dados"
TESTES = ROOT / "data-tests"
"""


def _snapshot_fake(pasta: Path, tid: str) -> Path:
    pasta.mkdir(parents=True, exist_ok=True)
    alvo = pasta / f"{tid}.tgz"
    interno = pasta / f"{tid}.txt"
    interno.write_text("x")
    with tarfile.open(alvo, "w:gz") as t:
        t.add(interno, arcname=f"{tid}.txt")
    interno.unlink()
    return alvo


def _fixtures(tmp_path):
    rollouts = [
        {"task_id": "a1", "reward": 1.0, "repo": "A", "patch_bytes": 500},
        {"task_id": "a2", "reward": 1.0, "repo": "A", "patch_bytes": 100},
        {"task_id": "b1", "reward": 1.0, "repo": "B", "patch_bytes": 10},
        {"task_id": "a3", "reward": 0.3, "repo": "A", "patch_bytes": 5},
    ]
    tasks = [
        {"instance_id": "a1", "repo": "A", "problem_statement": "p1", "test_patch": "tp1"},
        {"instance_id": "a2", "repo": "A", "problem_statement": "p2", "test_patch": "tp2"},
        {"instance_id": "b1", "repo": "B", "problem_statement": "p3", "test_patch": "tp3"},
        {"instance_id": "a3", "repo": "A", "problem_statement": "p4", "test_patch": "tp4"},
    ]
    snaps = tmp_path / "snapshots_origem"
    for tid in ("a1", "a2", "b1", "a3"):
        _snapshot_fake(snaps, tid)
    origens = {}
    for nome in ("treinar_grpo.py", "treino_utils.py", "reward.py"):
        p = tmp_path / nome
        p.write_text("# implementacao\n")
        origens[nome] = p
    vp = tmp_path / "verificar_patch.py"
    vp.write_text(FAKE_VERIFICAR)
    origens["verificar_patch.py"] = vp
    return rollouts, tasks, snaps, origens


def test_escolha_respeita_reward_e_repo(tmp_path):
    rollouts, tasks, snaps, origens = _fixtures(tmp_path)
    ids = montar_bundle(rollouts, tasks, snaps, origens, tmp_path / "bundle", n=2)
    assert ids == ["a2", "a1"]  # repo A (mais comum entre reward 1.0), patch_bytes crescente


def test_preambulo_verificar_patch_independente(tmp_path):
    rollouts, tasks, snaps, origens = _fixtures(tmp_path)
    destino = tmp_path / "bundle"
    montar_bundle(rollouts, tasks, snaps, origens, destino, n=2)
    copia = (destino / "verificar_patch.py").read_text()
    # sem linha SOLTA (início de linha) — a chamada só pode existir dentro do try
    soltas = [l for l in copia.splitlines() if l.startswith("ROOT = _achar_raiz()")]
    assert not soltas
    assert "except RuntimeError" in copia  # guarda
    assert "Path(__file__).resolve().parent" in copia  # fallback: pasta do bundle
    compile(copia, "verificar_patch.py", "exec")  # copia precisa ser python válido


def test_bundle_flat_tem_todos_os_arquivos(tmp_path):
    rollouts, tasks, snaps, origens = _fixtures(tmp_path)
    destino = tmp_path / "bundle"
    montar_bundle(rollouts, tasks, snaps, origens, destino, n=2)
    for nome in (
        "treinar_grpo.py",
        "treino_utils.py",
        "reward.py",
        "verificar_patch.py",
        "tasks.jsonl",
        "MANIFESTO.json",
    ):
        assert (destino / nome).exists(), nome
    for tid in ("a2", "a1"):
        assert (destino / "snapshots" / f"{tid}.tgz").exists()
    m = json.loads((destino / "MANIFESTO.json").read_text())
    assert m["tarefas"] == ["a2", "a1"]
    assert m["repo"] == "A"
    assert m["modelo_smoke"] == "google/gemma-4-12b-it"


def test_tasks_linhas_completas(tmp_path):
    rollouts, tasks, snaps, origens = _fixtures(tmp_path)
    destino = tmp_path / "bundle"
    montar_bundle(rollouts, tasks, snaps, origens, destino, n=3)
    linhas = [json.loads(l) for l in (destino / "tasks.jsonl").read_text().splitlines()]
    assert len(linhas) == 2  # só as escolhidas (repo A, reward 1.0)
    for l in linhas:
        assert {"instance_id", "repo", "problem_statement", "test_patch"} <= set(l)
