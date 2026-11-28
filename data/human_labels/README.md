What a human found by reading the same reviews, used by eval/compare_to_humans.py.
PROVISIONAL format (see NOTES.md). Two CSV files per review file, named after the business, e.g.
`JACKETOWN_themes_VIEW.csv` and `JACKETOWN_patterns_VIEW.csv` for `data/reviews/JACKETOWN_all_reviews_UNTAGGED.csv`.
Columns may be separated by `,` or `;` (Excel with European settings uses `;`); review ids inside a column are separated by `;`.

**…_themes_VIEW.csv**: each theme the human found, and the reviews where it appears.

| Column       | Rules |
|--------------|-------|
| `theme`      | Short name, e.g. "Late delivery". |
| `type`       | `problem` or `strength`. |
| `review_ids` | The review ids where it appears, separated by `;`. |

**…_patterns_VIEW.csv**: insights that come from looking at patterns across themes (used to check the lateral analysis).

| Column       | Rules |
|--------------|-------|
| `pattern`    | One sentence, e.g. "Damaged packaging mostly comes with late delivery on the winter jacket". |
| `themes`     | The themes it connects (names from the themes file), separated by `;`. |
| `review_ids` | The review ids that show it, separated by `;`. |

Example:

```
theme,type,review_ids
Late delivery,problem,R001;R004;R017
Damaged packaging,problem,R001;R017;R023
Clear sizing guide,strength,R002;R009

pattern,themes,review_ids
Damaged packaging mostly comes with late delivery,Late delivery;Damaged packaging,R001;R017
```
