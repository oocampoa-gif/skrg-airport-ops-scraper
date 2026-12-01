"""R8 data-integrity rules over the committed 2026 plan (skrg_plano).

These read the real ``plano/mde_2026.geojson`` so they fail if the committed
data regresses:

* every feature with estado ``en_obra_2026`` has a non-empty ``fuente``;
* NO feature in capa ``plan_maestro`` has estado ``operativo_2026``.
"""

from __future__ import annotations

from pathlib import Path

from skrg_plano.schema import load_plan

REPO_ROOT = Path(__file__).resolve().parents[1]
GEOJSON = REPO_ROOT / "plano" / "mde_2026.geojson"


def test_en_obra_features_have_non_empty_fuente() -> None:
    plan = load_plan(GEOJSON)
    en_obra = [f for f in plan.features if f.estado == "en_obra_2026"]
    # The 2026 optimization works are present in the data.
    assert en_obra, "expected at least one en_obra_2026 feature in the plan"
    for feature in en_obra:
        assert feature.fuente.strip(), (
            f"feature {feature.id!r} is en_obra_2026 but has an empty fuente"
        )


def test_no_plan_maestro_feature_is_operativo() -> None:
    plan = load_plan(GEOJSON)
    plan_maestro = [f for f in plan.features if f.capa == "plan_maestro"]
    assert plan_maestro, "expected plan_maestro features in the plan"
    offenders = [f.id for f in plan_maestro if f.estado == "operativo_2026"]
    assert not offenders, (
        f"plan_maestro features must not be operativo_2026: {offenders}"
    )


def test_every_feature_has_the_seven_required_properties() -> None:
    plan = load_plan(GEOJSON)
    for feature in plan.features:
        for value in (
            feature.id,
            feature.nombre,
            feature.tipo,
            feature.capa,
            feature.estado,
            feature.confianza,
            feature.fuente,
        ):
            assert isinstance(value, str) and value.strip()
