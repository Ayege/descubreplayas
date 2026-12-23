# Data license — CC BY-NC 4.0

The **code** in this repository is licensed under the PolyForm Noncommercial
License 1.0.0 (see [`LICENSE`](LICENSE)). The **beach dataset** is not: it is an original
compilation and is licensed separately.

## What this covers

| File | Contents |
| --- | --- |
| `dashboard/beaches_data.py` | Catalogue of 55 Dominican Republic beaches — coordinates, province, region, access type and description, entrance fee, parking, beach type, activities, wildlife, ecosystem, facilities, water conditions, best time to visit |
| `dashboard/beaches_i18n.py` | Spanish translations of that catalogue — 183 vocabulary terms plus per-beach prose for all 55 beaches |
| `dashboard/beach_profiles.py` | Hand-written "Conoce esta playa" content: teasers, species notes, geology and history for each beach, with sources |
| `dashboard/surf_data.py` | Per-spot physical calibration behind the surf ratings |
| `sql/schema.sql` (seed rows) | The zone and beach seed data derived from the above |

`dashboard/data/species_auto.json` is **not** covered by this licence. It holds
third-party records from [iNaturalist](https://www.inaturalist.org), which keep
their own licences, and each photo in it is shown with its own attribution and
licence. The marine tag on each species comes from [OBIS](https://obis.org). See
[its data card](docs/data-cards/species_auto.md).

Images under `dashboard/static/` keep the licence of their originals, listed per
image in `dashboard/data/beach_photos.json` and `dashboard/data/species_auto.json`.
We resize and re-encode them; images derived from CC BY-SA originals stay CC BY-SA.

Everything else in the repository — the pipeline, the API, the dashboard
code, the drift and ML models — is under the PolyForm Noncommercial License
1.0.0.

## Licence

These files are licensed under the
**[Creative Commons Attribution-NonCommercial 4.0 International License][cc-by-nc]**
(CC BY-NC 4.0).

You are free to **share** (copy and redistribute in any medium or format)
and **adapt** (remix, transform, and build upon the material), under two
conditions:

- **Attribution.** You must give appropriate credit, provide a link to the
  licence, and indicate if changes were made. You may do so in any
  reasonable manner, but not in any way that suggests the licensor endorses
  you or your use.
- **NonCommercial.** You may not use the material for commercial purposes,
  meaning uses primarily intended for or directed towards commercial
  advantage or monetary compensation.

The full legal text is at
<https://creativecommons.org/licenses/by-nc/4.0/legalcode>.

## Commercial use

Commercial use of this dataset needs written permission from the copyright
holder. Contact Ayesha Yege on
[LinkedIn](https://www.linkedin.com/in/ayesha-yege/) or open an issue on the
[project repository](https://github.com/Ayege/descubreplayas).

## Earlier versions

Versions of these files up to and including the git tag `last-apache-2.0`
were released under CC BY 4.0 and stay under that licence. Everything after
that tag is CC BY-NC 4.0.

## How to attribute

Copy this line into your credits, documentation, or data README:

> Beach data from **Descubre Playas RD** by Ayesha Yege, licensed under
> [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/).
> Source: <https://descubreplayas.com.do>

If you modified the data, say so — for example, "adapted from" instead of
"from".

## Where the underlying facts come from

The compilation is original; many of the individual facts are not. They were
assembled from Dominican Republic Ministry of Tourism guides, national-park
data, and travel references. Coordinates are approximate beach centroids.

Amenity, fee and access notes are local observations that change over time.
Treat them as a starting point rather than an authority, and do not rely on
the sargassum forecast alone for safety-critical decisions — see
[Limitations and known gaps](README.md#limitations-and-known-gaps).

Live sargassum detections, ocean currents, wind and map tiles come from
third-party services under their own terms and are **not** covered by this
licence. See [`NOTICE`](NOTICE) for that list.

[cc-by-nc]: https://creativecommons.org/licenses/by-nc/4.0/
