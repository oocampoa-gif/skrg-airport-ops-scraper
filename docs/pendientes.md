# Suposiciones a justificar y vacios de datos conocidos

This document lists every randomness variable in the `src/skrg_ops/samples.py` `VARIABLES` registry that currently lacks reliable real data. Each entry is a declared assumption or a known gap, with its justification and the default the Simul8 model should use. None of these is populated with fabricated observations: the pipeline emits ZERO rows for a variable it cannot measure, and the summary table flags it as `insuficiente` or `suposicion a justificar`.

The goal is to be honest about what the OpenSky historical `/flights/*` endpoints and the ADS-B tracks can and cannot measure, so the simulation inputs that come from assumptions are visible and defensible rather than hidden inside collected-looking numbers.

## go_around_probability (suposicion declarada)

- **Que es:** probability that an approach ends in a go-around (motor y al aire) instead of a landing.
- **Por que no se puede medir con estos endpoints:** OpenSky does not mark a go-around event, and the historical `/flights/departure` and `/flights/arrival` records plus the available ADS-B tracks are too sparse to infer one reliably without fabricating the event. Inferring it from trajectory shape would require dense, continuous tracks the pipeline does not have offline.
- **Default que debe usar la simulacion:** model it as a Bernoulli branch with a small probability `p` taken from a justified external source, for example a typical published go-around rate (commonly around 1 to 3 per 1000 approaches) or a figure provided by SKRG air traffic control. Start from a conservative default such as `p = 0.01` and document the source used.
- **Como justificarlo o conseguirlo despues:** cite the literature or ATC figure used for `p`, or later source it from an operator / ANSP dataset that records go-arounds explicitly. The variable stays tagged `assumption` in the registry until then.

## aircraft_category (parcialmente inferible)

- **Que es:** the aircraft emitter category mix (Light / Small / Large / Heavy ...) used to modulate separation and service time per category.
- **Por que es solo parcialmente inferible:** it is read from the OpenSky ADS-B emitter `category` field when present, but that field is often absent or reports `No information` / `No ADS-B category` (values 0 and 1), which carry no usable type. Those state vectors contribute nothing, so the category sample is incomplete. A full mix would need an icao24-to-type lookup table that is not available offline.
- **Default que debe usar la simulacion:** use the empirical category mix actually observed from ADS-B as the categorical distribution; for aircraft whose category is unknown, assign them to the dominant observed category (typically `Small` / `Large` for SKRG commercial traffic) or to an explicit `Unknown` class, and document the share that was unknown.
- **Como justificarlo o conseguirlo despues:** complete the mix with an icao24-to-aircraft-type registry (for example a licensed aircraft database) and re-derive, or justify the fallback share against a published SKRG fleet mix. Only observed categories are recorded; the fallback is applied in the model, not written as data.

## taxi_in_s (derivado de trazas /tracks/all)

- **Que es:** taxi-in time from touchdown to arrival at the stand.
- **Como se mide ahora:** `samples.derive_taxi_in_from_tracks` reads the per-flight `/tracks/all` trajectory (`FlightTrack` with an ordered `path` of waypoints carrying `on_ground` and a position). Touchdown is the first waypoint whose `on_ground` flips `False -> True` (the measured landing instant); arrival at the stand is the first on-ground waypoint at or after touchdown that lies within `DEFAULT_STAND_RADIUS_M` (400 m) of a configured gate, reusing `geometry.haversine`. The taxi-in value is `stand_time - touchdown_time`. Nothing is fabricated: a track without a clear touchdown-then-stand sequence (or with no gate in range) yields zero rows, and the instantaneous `/states/all` snapshot path still cannot measure it (`derive_taxi_in` returns zero). With the `/tracks/all` data taxi-in is a REAL source of randomness, giving five variables with real observations (interarrival, interdeparture, taxi-out, taxi-in, aircraft category).
- **Limitacion:** touchdown and stand-arrival are read from the ADS-B surface samples, which are sparse; the measured taxi-in bounds the true gate-in time rather than measuring it to the second, and depends on the configured gate positions. Present the fitted taxi-in distribution as an estimate from surface tracks.

## runway_occupancy_landing_s / runway_occupancy_takeoff_s (vacio de datos actual)

- **Que es:** runway occupancy time for landings (threshold crossing to runway vacated) and takeoffs (line-up to airborne).
- **Por que hoy dan cero observaciones:** each needs two paired runway instants (threshold-crossing and runway-vacated for a landing; line-up and airborne for a takeoff). The current ADS-B detector in `src/skrg_ops/metrics.py` records only a SINGLE runway-event instant per operation (the touchdown, or the start of the takeoff roll), not the paired enter/exit times, and the `/tracks/all` surface samples do not reliably mark the runway-vacated / airborne instant at the threshold. Deriving the second instant from the data on hand would mean fabricating it, so the derivers return zero observations by design and both the sample-size report and the summary flag these variables as `insuficiente` (required-n `pendiente`, never `0 / 0 suficiente`).
- **Default que debe usar la simulacion:** until paired instants are available, use a justified service-time default per activity, for example a fixed or triangular runway-occupancy time from published airport values (commonly around 50 to 70 seconds for a landing roll-out and runway vacate). Document the source of each default.
- **Como justificarlo o conseguirlo despues:** extend `metrics.detect_operations` (or the `/tracks/all` extraction) to emit the paired threshold-crossing / runway-vacated / airborne instants, then re-derive these variables from real data. The registry keeps them tagged `derived_adsb` so they are listed as pending rather than silently missing.
