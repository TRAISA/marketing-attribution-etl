# Power BI build guide: Kolom.AI Marketing Attribution

Step-by-step instructions for building `kolom_marketing_attribution.pbix` from the CSV exports in
this folder. You need Power BI Desktop (free, Windows). Budget 2 to 3 hours.

## 1. Get the data

The committed CSVs are enough. To rebuild them, run `make setup`, `make run` and `make export`.

**Home → Get data → Text/CSV**, then load each file below. Keep the query name the same as the
file name.

| File | Table type |
|---|---|
| `data/star/fact_daily_channel.csv` | Fact: sessions, funnel steps and spend per day, channel and campaign |
| `data/star/fact_attribution.csv` | Fact: credit per model, person and touchpoint |
| `data/star/fact_payments.csv` | Fact: charges and refunds (refunds negative) |
| `data/star/dim_customer.csv` | Dimension: one row per person, no personal data |
| `data/star/dim_channel.csv` | Dimension |
| `data/star/dim_campaign.csv` | Dimension |
| `data/star/dim_model.csv` | Dimension: the three attribution models |
| `data/star/dim_date.csv` | Dimension (date table) |

## 2. Check the data types (Power Query)

- All `*_key` columns, `sessions`, `*_sessions`, `clicks`, `impressions`, `devices` and `is_customer`: **Whole number**
- `spend`, `amount`, `mrr` and `net_revenue`: **Fixed decimal number**
- `credit`: **Decimal number**. Not fixed decimal, which would round 1/3 to 0.3333.
- Date and time columns (`*_at`, `created`): **Date/Time**. `full_date`, `month_start` and `week_start`: **Date**.

Click **Close & Apply**.

## 3. Mark the date table

Select `dim_date` → **Mark as date table** → choose `full_date`.

## 4. Relationships (Model view)

Delete any relationships Power BI auto-detected, then create these. All are many-to-one, with
single-direction filtering from the dimension to the fact.

| From (many side) | To (one side) |
|---|---|
| `fact_daily_channel[date_key]` | `dim_date[date_key]` |
| `fact_daily_channel[channel_key]` | `dim_channel[channel_key]` |
| `fact_daily_channel[campaign_key]` | `dim_campaign[campaign_key]` |
| `fact_attribution[trial_date_key]` | `dim_date[date_key]` |
| `fact_attribution[channel_key]` | `dim_channel[channel_key]` |
| `fact_attribution[campaign_key]` | `dim_campaign[campaign_key]` |
| `fact_attribution[model_key]` | `dim_model[model_key]` |
| `fact_attribution[person_key]` | `dim_customer[person_key]` |
| `fact_payments[person_key]` | `dim_customer[person_key]` |
| `fact_payments[date_key]` | `dim_date[date_key]` |

A date filter now applies to spend and sessions by their own day, and to attribution by the day
of the trial. Hide every `*_key` column from report view.

## 5. Theme

**View → Themes → Browse for themes** → `kolom_theme.json` in this folder.

## 6. Measures

**Home → Enter data** → name the table `_Measures` → **Load**. Then create every measure in
`../measures.md`.

## 7. Pages

Every page gets a single-select slicer on `dim_model[model]` (default: Last touch) and one on
`dim_date[year]`, plus a footer text box: *"Synthetic data for a portfolio project."*

### Page 1: Channel Performance

- **Cards:** Spend, Credited Customers, CAC, ROAS
- **Scatter:** X = CAC, Y = ROAS, Details = `dim_channel[channel_name]`, Size = Spend. Title: "Newsletter wins on both cost and return"
- **Clustered bar:** Y = channel, X = ROAS. Duplicate this page's visual and switch the model slicer to show how the ranking moves
- **Table:** channel, Spend, Credited Customers, CAC, ROAS, Avg Plan Price, Payback Months

### Page 2: Funnel

- **Funnel visual:** Sessions → Pricing views → Trial Sessions → Credited Customers. Use the measures as separate values, or build a small step table if you prefer
- **Clustered column:** X = channel, Y = Trial Rate. Title: "Meta visits rarely turn into trials"
- **Line chart:** X = `dim_date[month_start]`, Y = Sessions, Legend = channel

### Page 3: Campaign ROAS

- **Table:** `dim_campaign[campaign_name]`, channel, Spend, Clicks, CPC, Credited Customers, CAC, ROAS, with conditional formatting on ROAS
- **Bar:** Y = campaign, X = ROAS, sorted descending

Write titles that state the finding, and check them against the numbers on the page.

## 8. Check the numbers

Compare against `data/kpi/channel_kpis.csv`, as described at the end of `measures.md`.

## 9. Save and publish

1. Save as `dashboards/powerbi/kolom_marketing_attribution.pbix`, then export a PDF.
2. Take a screenshot of each page and save it in `docs/images/` as `powerbi_channels.png`, `powerbi_funnel.png` and `powerbi_campaigns.png`.
3. In the README, tick the "Power BI report" task.
