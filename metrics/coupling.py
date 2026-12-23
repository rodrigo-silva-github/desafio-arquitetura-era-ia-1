#!/usr/bin/env python3
"""Mede o acoplamento dos componentes de `app/helpdesk/` e desenha o grafico A x I.

A regua e a do requisito 3 do desafio, fixa, para que as medicoes sejam comparaveis:

  componente   cada modulo `.py` de `app/helpdesk/`, incluindo subpastas, identificado
               pelo caminho com pontos (ex.: `adapters.gateway`), exceto `__init__.py`
  dependencia  um import, relativo ou absoluto, que resolve para outro componente
               (ex.: `from ..ports import Gateway` ou `from helpdesk import config`);
               bibliotecas externas e da biblioteca padrao nao contam
  Ca           quantos componentes importam este
  Ce           quantos este importa
  I            Ce / (Ce + Ca), ou 0 quando os dois sao zero
  A            classes abstratas (que herdam de `typing.Protocol` ou `abc.ABC`) dividido
               pelo total de classes do modulo, ou 0 quando o modulo nao tem classes
  D            |A + I - 1|

Uso:

  python coupling.py <caminho-para-app/helpdesk> --name <nome-da-medicao>

Grava `metrics/results/<nome>.csv` (cabecalho `component,ca,ce,i,a,d`) e, se o
matplotlib estiver disponivel, `metrics/results/<nome>.png` com a Main Sequence.
"""

import argparse
import ast
import csv
import sys
from pathlib import Path

# Bases que contam como classe abstrata, pelo nome simples ou qualificado.
BASES_ABSTRATAS = {"Protocol", "typing.Protocol", "ABC", "abc.ABC"}

CABECALHO = ["component", "ca", "ce", "i", "a", "d"]


def componentes(caminho: Path) -> dict[str, Path]:
    """Mapa componente -> arquivo, segundo a regua (sem __init__.py)."""
    encontrados = {}
    for arquivo in sorted(caminho.rglob("*.py")):
        if arquivo.name == "__init__.py":
            continue
        relativo = arquivo.relative_to(caminho).with_suffix("")
        encontrados[".".join(relativo.parts)] = arquivo
    return encontrados


def _nome_da_base(base: ast.expr) -> str:
    if isinstance(base, ast.Name):
        return base.id
    if isinstance(base, ast.Attribute):
        partes = []
        atual = base
        while isinstance(atual, ast.Attribute):
            partes.append(atual.attr)
            atual = atual.value
        if isinstance(atual, ast.Name):
            partes.append(atual.id)
            return ".".join(reversed(partes))
    if isinstance(base, ast.Subscript):  # Protocol[...] / ABC[...]
        return _nome_da_base(base.value)
    return ""


def classe_abstrata(node: ast.ClassDef) -> bool:
    return any(_nome_da_base(base) in BASES_ABSTRATAS for base in node.bases)


def _modulo_do_no(node: ast.ImportFrom, pacote: list[str], pacote_raiz: str,
                  destino: dict[str, Path]) -> set[str]:
    """Componentes importados por um `from ... import ...`."""
    if node.level:  # relativo: parte do pacote do modulo atual, subindo (level - 1)
        sobe = node.level - 1
        pacote_alvo = pacote[: len(pacote) - sobe] if sobe else list(pacote)
        if node.module:
            alvo = pacote_alvo + node.module.split(".")
            candidatos = [".".join(alvo)]
            candidatos.extend(".".join(alvo + [nome.name]) for nome in node.names)
        else:
            candidatos = [".".join(pacote_alvo + [nome.name]) for nome in node.names]
    else:  # absoluto: so conta se comeca pelo pacote raiz medido
        partes = node.module.split(".") if node.module else []
        if not partes or partes[0] != pacote_raiz:
            return set()
        alvo = partes[1:]
        candidatos = [".".join(alvo)]
        candidatos.extend(".".join(alvo + [nome.name]) for nome in node.names)

    return {c for c in candidatos if c in destino}


def dependencias(arquivo: Path, componente: str, pacote_raiz: str,
                 destino: dict[str, Path]) -> set[str]:
    """Componentes que este modulo importa (sem contar ele mesmo)."""
    arvore = ast.parse(arquivo.read_text(encoding="utf-8"))
    pacote = componente.split(".")[:-1]
    encontrados: set[str] = set()

    for node in ast.walk(arvore):
        if isinstance(node, ast.ImportFrom):
            encontrados |= _modulo_do_no(node, pacote, pacote_raiz, destino)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                partes = alias.name.split(".")
                if partes[0] != pacote_raiz:
                    continue  # biblioteca externa ou da biblioteca padrao
                candidato = ".".join(partes[1:])
                if candidato in destino:
                    encontrados.add(candidato)

    encontrados.discard(componente)
    return encontrados


def contagem_de_classes(arquivo: Path) -> tuple[int, int]:
    """(total de classes, classes abstratas) do modulo."""
    arvore = ast.parse(arquivo.read_text(encoding="utf-8"))
    total = 0
    abstratas = 0
    for node in ast.walk(arvore):
        if isinstance(node, ast.ClassDef):
            total += 1
            if classe_abstrata(node):
                abstratas += 1
    return total, abstratas


def arredondar(valor: float) -> str:
    return f"{valor:.2f}"


def medir(caminho: Path) -> list[dict[str, object]]:
    destino = componentes(caminho)
    pacote_raiz = caminho.name

    importados = {nome: dependencias(arquivo, nome, pacote_raiz, destino)
                  for nome, arquivo in destino.items()}

    linhas = []
    for nome, arquivo in sorted(destino.items()):
        ce = len(importados[nome])
        ca = sum(1 for outro in importados if outro != nome and nome in importados[outro])
        i = ce / (ce + ca) if (ce + ca) else 0.0

        total_classes, classes_abstratas = contagem_de_classes(arquivo)
        a = classes_abstratas / total_classes if total_classes else 0.0
        d = abs(a + i - 1)

        linhas.append({
            "component": nome,
            "ca": ca,
            "ce": ce,
            "i": arredondar(i),
            "a": arredondar(a),
            "d": arredondar(d),
        })
    return linhas


def gravar_csv(linhas: list[dict[str, object]], saida_csv: Path) -> None:
    saida_csv.parent.mkdir(parents=True, exist_ok=True)
    with saida_csv.open("w", encoding="utf-8", newline="") as arquivo:
        escritor = csv.DictWriter(arquivo, fieldnames=CABECALHO, lineterminator="\n")
        escritor.writeheader()
        escritor.writerows(linhas)


def gravar_grafico(linhas: list[dict[str, object]], saida_png: Path, nome: str) -> str:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import Polygon
    except ModuleNotFoundError:
        return ("matplotlib nao esta instalado: o CSV foi gravado, mas o grafico nao. "
                "Rode pelo container de metrics (ver README) ou instale matplotlib.")

    eixo_i = [float(linha["i"]) for linha in linhas]
    eixo_a = [float(linha["a"]) for linha in linhas]

    figura, eixo = plt.subplots(figsize=(9, 7))
    eixo.add_patch(Polygon([(0, 0), (0.5, 0), (0, 0.5)], closed=True,
                           facecolor="#f4c7c7", edgecolor="none", zorder=0,
                           label="zona de dor (A < 0,5 e I < 0,5 e D >= 0,5)"))
    eixo.plot([0, 1], [1, 0], color="#444444", linewidth=1.5, zorder=1,
              label="Main Sequence (A + I = 1)")
    eixo.scatter(eixo_i, eixo_a, s=48, color="#1f4e79", zorder=2, label="componentes")

    # rotulos empilhados quando dois ou mais componentes caem no mesmo ponto;
    # os pontos colados na borda direita recebem o rotulo a esquerda
    ja_no_ponto: dict[tuple[float, float], int] = {}
    for linha in linhas:
        ponto = (float(linha["i"]), float(linha["a"]))
        nivel = ja_no_ponto.get(ponto, 0)
        ja_no_ponto[ponto] = nivel + 1
        deslocamento = (7, 5 + nivel * 11)
        alinhamento = "left"
        if ponto[0] >= 0.9:
            deslocamento = (-8, 5 + nivel * 11)
            alinhamento = "right"
        eixo.annotate(linha["component"], ponto, textcoords="offset points",
                      xytext=deslocamento, ha=alinhamento, fontsize=9)

    eixo.set_xlim(-0.05, 1.05)
    eixo.set_ylim(-0.05, 1.05)
    eixo.set_xlabel("I - Instabilidade (Ce / (Ce + Ca))")
    eixo.set_ylabel("A - Abstracao (classes abstratas / classes)")
    eixo.set_title(f"Main Sequence dos componentes de app/helpdesk/ - {nome}")
    eixo.grid(alpha=0.25)
    eixo.legend(loc="upper right", fontsize=9)

    saida_png.parent.mkdir(parents=True, exist_ok=True)
    figura.tight_layout()
    figura.savefig(saida_png, dpi=140)
    plt.close(figura)
    return f"grafico gravado em {saida_png}"


def main() -> int:
    parser = argparse.ArgumentParser(description="Mede Ca, Ce, I, A e D de app/helpdesk/.")
    parser.add_argument("caminho", type=Path, help="pasta app/helpdesk/ de qualquer checkout")
    parser.add_argument("--name", required=True, help="nome da medicao (ex.: v1-coupled)")
    parser.add_argument("--results", type=Path,
                        default=Path(__file__).resolve().parent / "results",
                        help="pasta de saida (padrao: metrics/results)")
    args = parser.parse_args()

    if not args.caminho.is_dir():
        print(f"caminho invalido: {args.caminho}", file=sys.stderr)
        return 2

    linhas = medir(args.caminho)
    if not linhas:
        print(f"nenhum componente encontrado em {args.caminho}", file=sys.stderr)
        return 2

    saida_csv = args.results / f"{args.name}.csv"
    saida_png = args.results / f"{args.name}.png"
    gravar_csv(linhas, saida_csv)

    largura = max(len(linha["component"]) for linha in linhas)
    print(f"{'component'.ljust(largura)}  ca  ce     i     a     d")
    for linha in linhas:
        print(f"{linha['component'].ljust(largura)}  {linha['ca']:>2}  {linha['ce']:>2}"
              f"  {linha['i']:>4}  {linha['a']:>4}  {linha['d']:>4}")
    print(f"\nCSV gravado em {saida_csv}")
    print(gravar_grafico(linhas, saida_png, args.name))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
