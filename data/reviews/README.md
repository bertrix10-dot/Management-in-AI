Review files to analyse go here, one review per row (e.g. a CSV file with a header row), one file per business,
e.g. `JACKETOWN_all_reviews_UNTAGGED.csv`. Columns may be separated by `,` or `;` (Excel with European settings uses `;`).

| Column    | In the review form   | Rules |
|-----------|----------------------|-------|
| `id`      | Review id            | Unique within the file. Findings cite this id. |
| `product` | Product name         | The product or service purchased. May be empty if unknown. |
| `buyer`   | Buyer name           | Replaced by an anonymous key when loaded; names never reach the model or the page. |
| `date`    | Date                 | `YYYY-MM-DD`. |
| `rating`  | Rating (1-5)         | Whole number from 1 to 5. |
| `comment` | Comments             | The review text. May be empty (a rating with no comment). |

Example:

```
id,product,buyer,date,rating,comment
R001,Winter jacket,Ana López,2026-03-14,2,"Arrived a week late and the box was crushed."
R002,Winter jacket,Marco Rossi,2026-03-15,5,"Warm, and the sizing guide was spot on."
R003,Delivery service,Ana López,2026-04-02,1,
```
