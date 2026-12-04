# Split female tool

```sh
kayakgen init hull.json
kayakgen female-tool hull.json docs/examples/female-tool/split.json female-tool
```

The worked profile forms a closed exterior blank. Its parting line follows the widest point on each transverse half-section. Two axial segments each have a lower and upper tool. Tapered bosses on the side flanges meet matching recesses, and two removable flat end plates close the stems. The assembled parts share design coordinates, with amidships at x = 0, starboard along positive y and up along positive z. Axial butt joints require a common bed, external alignment to the station datums, and clamps.

`compensation_scale` is a linear allowance about the design origin. The example uses 1.002, giving a 0.2% enlargement in each direction. The exported flange width and backing thickness are tool dimensions in metres. At a tiny reversal of the sampled draw direction the example permits up to 0.002 mm of transverse draw relief. Larger reversals hold the tool. Setting `max_draw_relief_m` to zero preserves the exact draw criterion. `lower_single` supports a vertically released lower shell; `exterior_single` exercises the draw check on the complete exterior.

Open `assembly.3mf` to inspect all parts in assembled position in millimetres. The exporter compares every 3MF triangle to its inspected STL after conversion from metres. The assembly manifest gives each solid's SHA-256, placement and pull direction. Pull direction means motion of the design relative to that mold part. `sections.csv` and the SVG sheets overlay finished, compensated and tool curves. Each SVG has 1:1 millimetre dimensions. The digital assembly compares the flange surfaces and checks axial joins, end plates, solid orientation, closure and shop dimensions. The exporter sections the binary solids at the specified stations, including joins and ends, and half-way between successive stations. Separate tolerances apply to agreement with the source sections at stations and between them.

`trim.json` gives seam trim references, the cockpit rim and its post-cure opening, and any circular insert machining references declared in the profile. The cockpit allowance is a radial-plan allowance on the ellipse semiaxes. These operations take place on the molded shell after cure. The tool encloses the finished outer surface; interior laminate, fittings and fit are evaluated in the laminate package.

The process capability and dimensions in this example are synthetic. The resulting `go` records digital inspection of the selected inputs. Coupon results, clamping design, as-built clearances, process compatibility and demolding evidence remain separate.
