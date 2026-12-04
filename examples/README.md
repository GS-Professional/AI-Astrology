# Reading the output

- `summary.example.json` shows actual computed values for a synthetic chart. It demonstrates the Ascendant, keyed planet and house views, and canonical lookup paths.
- `chart.shape.json` maps fields observed in a full synthetic chart to their JSON types. It includes the large optional tables.
- `evidence.shape.json` does the same for a synthetic career question with an explicit timing window.

In the shape files, a string such as `"number"` denotes a value type. `{"$array":[...]}` describes the distinct item shapes observed in an array. An empty shape array means the sample had no rows. Object keys that depend on the native, date, section, or query are examples. Optional fields and errors vary at runtime. See [the output contract](../docs/OUTPUT_CONTRACT.md) for the stable conventions and authority of each file.

## A brief consultation

If a hypothetical chart supports marriage but shows repeated strain around daily obligations, and the dates do not converge, the public reading might say:

> I would expect marriage to be a real possibility. Ease is the weaker part of this chart. The marriage ruler has enough strength to carry the promise, but the repeated pressure on Venus makes daily friction a bigger concern than finding someone. I can place a period when relationships come to the fore. I cannot place a wedding in it.

The exact chart facts and source passages belong in the analysis. The public text should reflect the actual weight of those facts. Use this example for tone only.
