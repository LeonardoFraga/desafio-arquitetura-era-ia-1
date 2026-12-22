"""Mede o acoplamento dos componentes de um pacote helpdesk (Ca, Ce, I, A, D).

Uso: python3 metrics/coupling.py <checkout>/app/helpdesk <nome> [--output <pasta>]
"""
import argparse
import ast
import csv
import math
import sys
from fractions import Fraction
from html import escape
from importlib.util import resolve_name
from pathlib import Path
from typing import NamedTuple

PACKAGE = "helpdesk"
ABSTRACT_BASES = (("typing", "Protocol"), ("abc", "ABC"))
HALF = Fraction(1, 2)


class MeasurementError(Exception):
    pass


class Metrics(NamedTuple):
    ca: int
    ce: int
    i: Fraction
    a: Fraction
    d: Fraction

    @property
    def in_pain_zone(self):
        return self.a < HALF and self.i < HALF and self.d >= HALF


def compute(ca, ce, abstract, classes):
    i = Fraction(ce, ca + ce) if ca + ce else Fraction(0)
    a = Fraction(abstract, classes) if classes else Fraction(0)
    return Metrics(ca, ce, i, a, abs(a + i - 1))


def parse_components(root):
    if not root.is_dir():
        raise MeasurementError(f"o caminho não existe ou não é uma pasta: {root}")
    if root.resolve().name != PACKAGE or not (root / "__init__.py").is_file():
        raise MeasurementError(f"a pasta a medir deve ser a do pacote {PACKAGE} (ex.: app/{PACKAGE}): {root}")
    trees = {}
    for path in sorted(root.rglob("*.py")):
        if path.name == "__init__.py":
            continue
        name = ".".join(path.relative_to(root).with_suffix("").parts)
        try:
            trees[name] = ast.parse(path.read_bytes(), str(path))
        except (SyntaxError, ValueError) as error:
            version = ".".join(map(str, sys.version_info[:2]))
            raise MeasurementError(f"o Python {version} não conseguiu ler {path}: {error}")
    if not trees:
        raise MeasurementError(f"nenhum módulo .py além de __init__.py em: {root}")
    return trees


def imported_names(node, package):
    """Para cada nome importado, os módulos absolutos que ele pode indicar, do mais específico ao menos."""
    if isinstance(node, ast.Import):
        return [(alias.name,) for alias in node.names]
    if isinstance(node, ast.ImportFrom):
        try:
            origin = resolve_name("." * node.level + (node.module or ""), package)
        except ImportError:
            return []
        return [(f"{origin}.{alias.name}", origin) for alias in node.names]
    return []


def resolved_imports(tree, component, components):
    modules = {f"{PACKAGE}.{name}": name for name in components}
    package = f"{PACKAGE}.{component}".rpartition(".")[0]
    for node in ast.walk(tree):
        for candidates in imported_names(node, package):
            yield node, candidates, next((modules[name] for name in candidates if name in modules), None)


def dependencies(tree, component, components):
    return {target for _, _, target in resolved_imports(tree, component, components)} - {component, None}


def uncounted_import_warnings(root, trees):
    packages = {".".join((PACKAGE, *path.parent.relative_to(root).parts)) for path in root.rglob("__init__.py")}
    for component, tree in trees.items():
        path = root.joinpath(*component.split(".")).with_suffix(".py")
        uncounted = {}
        for node, candidates, target in resolved_imports(tree, component, trees):
            if target is None and packages.intersection(candidates):
                uncounted.setdefault(node, []).append(candidates[0])
        for node, names in uncounted.items():
            yield (
                f"{path}:{node.lineno}: em \"{ast.unparse(node)}\", {', '.join(names)} só chega a um __init__.py"
                " e não entra na contagem; importe do módulo que define o nome"
            )


def count_classes(tree):
    nodes = list(ast.walk(tree))
    abstract_names = set()
    for node in nodes:
        for module, base in ABSTRACT_BASES:
            if isinstance(node, ast.Import):
                abstract_names |= {f"{n.asname or n.name}.{base}" for n in node.names if n.name == module}
            elif isinstance(node, ast.ImportFrom) and node.module == module and not node.level:
                abstract_names |= {n.asname or n.name for n in node.names if n.name == base}

    def is_abstract(node):
        bases = (b.value if isinstance(b, ast.Subscript) else b for b in node.bases)
        return any(ast.unparse(b) in abstract_names for b in bases)

    classes = [node for node in nodes if isinstance(node, ast.ClassDef)]
    return sum(map(is_abstract, classes)), len(classes)


def measure(trees):
    imports = {name: dependencies(tree, name, trees) for name, tree in trees.items()}
    return {
        name: compute(sum(name in used for used in imports.values()), len(imports[name]), *count_classes(trees[name]))
        for name in sorted(trees)
    }


def two_places(value):
    return f"{float(round(value, 2)):.2f}"


def write_csv(path, results):
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(("component", "ca", "ce", "i", "a", "d"))
        for name, m in results.items():
            writer.writerow((name, m.ca, m.ce, two_places(m.i), two_places(m.a), two_places(m.d)))


WIDTH, HEIGHT = 860, 760
LEFT, TOP, SIDE = 80, 110, 580
RADIUS, LINE_HEIGHT, CHAR_WIDTH = 6, 15, 7
INK, MUTED, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
BLUE, RED = "#257de0", "#dc3c3d"
LABEL_GAP = 6
ZONE_CAPTION = (LEFT + 12, TOP + 0.75 * SIDE)
SEQUENCE_CAPTION_SPAN = (0.4, 0.62)


def to_x(i):
    return LEFT + float(i) * SIDE


def to_y(a):
    return TOP + (1 - float(a)) * SIDE


def text(x, y, content, size=12, fill=INK, extra=""):
    return f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}"{extra}>{escape(content)}</text>'


def line(x1, y1, x2, y2, stroke, extra=""):
    return f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{stroke}"{extra}/>'


def collisions(box, others):
    left, top, right, bottom = box
    return sum(left < r and l < right and top < b and t < bottom for l, t, r, b in others)


def label_positions(x, y, names):
    """Caixas possíveis para os nomes ao lado de uma haste vertical, primeiro acima do ponto e depois abaixo."""
    width, height = max(map(len, names)) * CHAR_WIDTH, len(names) * LINE_HEIGHT
    gaps = range(12, SIDE, 6)
    for top in [y - gap - height for gap in gaps] + [y + gap for gap in gaps]:
        stem = (x - 1, min(top, y), x + 1, max(top + height, y))
        yield (x + LABEL_GAP, top, x + LABEL_GAP + width, top + height), stem
        yield (x - LABEL_GAP - width, top, x - LABEL_GAP, top + height), stem


def place_labels(points):
    zone_x, zone_y = ZONE_CAPTION
    markers = [(to_x(i) - LABEL_GAP, to_y(a) - 30, to_x(i) + LABEL_GAP, to_y(a) + 8) for i, a in points]
    obstacles = [
        (-math.inf, -math.inf, LEFT, math.inf),
        (WIDTH, -math.inf, math.inf, math.inf),
        (-math.inf, -math.inf, math.inf, TOP - 40),
        (-math.inf, to_y(0), math.inf, math.inf),
        (zone_x, zone_y - 14, zone_x + 88, zone_y + 6),
        *markers,
    ]
    for step in range(101):
        i = step / 100
        x, y = to_x(i), to_y(1 - i)
        caption = 18 if SEQUENCE_CAPTION_SPAN[0] <= i <= SEQUENCE_CAPTION_SPAN[1] else 0
        obstacles.append((x - 4, y - 4 - caption, x + 4 + caption, y + 4))
    placed = {}
    for point in sorted(points, reverse=True):
        boxes = [box for box, _ in placed.values()]
        stems = [stem for _, stem in placed.values()]
        x, y = to_x(point[0]), to_y(point[1])
        placed[point] = min(
            label_positions(x, y, points[point]),
            key=lambda position: (
                collisions(position[0], obstacles + boxes + stems) + collisions(position[1], boxes + markers)
            ),
        )
    return placed


def render_svg(title, results):
    points = {}
    for name, m in results.items():
        points.setdefault((m.i, m.a), []).append(name)
    labels = place_labels(points)

    x0, x1, y0, y1 = to_x(0), to_x(1), to_y(0), to_y(1)
    middle = ' text-anchor="middle"'
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}"'
        ' role="img" font-family="system-ui, -apple-system, \'Segoe UI\', sans-serif">',
        f"<title>{escape(title)}: abstração por instabilidade</title>",
        f'<rect width="{WIDTH}" height="{HEIGHT}" fill="#ffffff"/>',
        text(LEFT, 32, f"Acoplamento: {title}", 20, extra=' font-weight="600"'),
        f'<polygon points="{x0},{y0} {to_x(0.5)},{y0} {x0},{to_y(0.5)}" fill="{RED}" fill-opacity="0.1"/>',
    ]
    for x, color, label in (
        (LEFT, BLUE, "Fora da zona de dor"),
        (LEFT + 160, RED, "Na zona de dor (A < 0,5, I < 0,5 e D ≥ 0,5)"),
    ):
        parts += [f'<circle cx="{x + 6}" cy="51" r="{RADIUS}" fill="{color}"/>', text(x + 18, 55, label, fill=MUTED)]
    for tick, label in ((0, "0"), (0.25, "0,25"), (0.5, "0,5"), (0.75, "0,75"), (1, "1")):
        x, y, stroke = to_x(tick), to_y(tick), GRID if tick else AXIS
        parts += [
            line(x, y0, x, y1, stroke),
            line(x0, y, x1, y, stroke),
            text(x, y0 + 20, label, fill=MUTED, extra=middle),
            text(x0 - 10, y + 4, label, fill=MUTED, extra=' text-anchor="end"'),
        ]
    center_x, center_y = to_x(0.5), to_y(0.5)
    start = SEQUENCE_CAPTION_SPAN[0]
    caption_x, caption_y = to_x(start) + 8, to_y(1 - start) - 8
    parts += [
        line(x0, y1, x1, y0, MUTED, ' stroke-width="1.5" stroke-dasharray="6 4"'),
        text(caption_x, caption_y, "Main Sequence (A + I = 1)", fill=MUTED,
             extra=f' transform="rotate(45 {caption_x:.1f} {caption_y:.1f})"'),
        text(*ZONE_CAPTION, "Zona de dor", 13, extra=' font-weight="600"'),
        text(center_x, y0 + 46, "Instabilidade (I)", 13, MUTED, middle),
        text(28, center_y, "Abstração (A)", 13, MUTED, f'{middle} transform="rotate(-90 28 {center_y:.1f})"'),
    ]
    for (i, a), (box, stem) in labels.items():
        x = to_x(i)
        parts.append(line(x, stem[1], x, stem[3], AXIS))
        side, anchor = (LABEL_GAP, "") if box[0] > x else (-LABEL_GAP, ' text-anchor="end"')
        for row, name in enumerate(points[i, a]):
            parts.append(text(x + side, box[1] + 12 + row * LINE_HEIGHT, name, extra=anchor))
    for (i, a), names in points.items():
        m = results[names[0]]
        tooltip = f"{', '.join(names)}: I {two_places(i)}, A {two_places(a)}, D {two_places(m.d)}"
        parts.append(
            f'<circle cx="{to_x(i):.1f}" cy="{to_y(a):.1f}" r="{RADIUS}" fill="{RED if m.in_pain_zone else BLUE}"'
            f' stroke="#ffffff" stroke-width="2" paint-order="stroke"><title>{escape(tooltip)}</title></circle>'
        )
    return "\n".join(parts + ["</svg>", ""])


def main(argv=None):
    parser = argparse.ArgumentParser(description="Mede Ca, Ce, I, A e D por componente e desenha o gráfico A × I.")
    parser.add_argument("source", type=Path, help="pasta app/helpdesk/ do checkout a medir")
    parser.add_argument("name", help="nome da medição, usado nos arquivos gerados")
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent / "results",
                        help="pasta dos resultados (padrão: results/ ao lado do script)")
    args = parser.parse_args(argv)
    if not args.name or Path(args.name).name != args.name:
        parser.error(f"o nome não pode ser vazio nem conter separador de pasta: {args.name!r}")
    try:
        trees = parse_components(args.source)
    except MeasurementError as error:
        parser.exit(1, f"erro: {error}\n")
    for warning in uncounted_import_warnings(args.source, trees):
        print(f"aviso: {warning}", file=sys.stderr)
    results = measure(trees)
    args.output.mkdir(parents=True, exist_ok=True)
    csv_path, svg_path = (args.output / f"{args.name}{suffix}" for suffix in (".csv", ".svg"))
    write_csv(csv_path, results)
    svg_path.write_bytes(render_svg(args.name, results).encode("utf-8"))
    print(csv_path, svg_path, sep="\n")


if __name__ == "__main__":
    main()
