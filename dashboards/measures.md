# DAX measures

Every measure for the Kolom.AI marketing attribution report. Create them in a measure table
named `_Measures` (see `powerbi/BUILD_GUIDE.md`, step 6). Table and column names match the CSV
files in `powerbi/data/star/`.

**Business rules.** These match the SQL views in `sql/attribution/`.

- **Attribution** gives each person one unit of credit for their trial, split across the sessions in the 90 days before it.
  - **First touch:** all credit to the first session.
  - **Last touch:** all credit to the session in which the trial started.
  - **Linear:** credit split equally across every session.
- **Revenue** means net revenue to date: charges minus refunds, before tax.
- **CAC** is spend divided by credited paying customers. **ROAS** is credited revenue divided by spend.

Pick the model with a single-select slicer on `dim_model[model]`. Spend and session measures
don't depend on the model.

## Traffic and spend

| Measure | DAX | Format |
|---|---|---|
| Spend | `SUM ( fact_daily_channel[spend] )` | $#,0 |
| Sessions | `SUM ( fact_daily_channel[sessions] )` | #,0 |
| Clicks | `SUM ( fact_daily_channel[clicks] )` | #,0 |
| CPC | `DIVIDE ( [Spend], [Clicks] )` | $#,0.00 |
| Pricing Page Rate | `DIVIDE ( SUM ( fact_daily_channel[pricing_sessions] ), [Sessions] )` | 0.0% |
| Trial Sessions | `SUM ( fact_daily_channel[trial_sessions] )` | #,0 |
| Trial Rate | `DIVIDE ( [Trial Sessions], [Sessions] )` | 0.00% |

## Attribution (depends on the selected model)

| Measure | Format | What it means |
|---|---|---|
| Credited Trials | #,0.0 | Trials credited to the channel or campaign |
| Credited Customers | #,0.0 | Paying customers credited to the channel or campaign |
| Credited Revenue | $#,0 | Net revenue to date of those customers, times the credit |
| CAC | $#,0 | Cost to acquire one paying customer |
| ROAS | 0.00"x" | Revenue returned per dollar spent |
| Avg Plan Price | $#,0 | Average monthly plan price of credited customers |
| Payback Months | 0.0 | Months of plan revenue needed to earn back the CAC |
| Trial to Paid | 0.0% | Share of credited trials that became paying customers |

```DAX
Credited Trials =
SUM ( fact_attribution[credit] )

Credited Customers =
SUMX ( fact_attribution, fact_attribution[credit] * RELATED ( dim_customer[is_customer] ) )

Credited Revenue =
SUMX ( fact_attribution, fact_attribution[credit] * RELATED ( dim_customer[net_revenue] ) )

CAC =
DIVIDE ( [Spend], [Credited Customers] )

ROAS =
DIVIDE ( [Credited Revenue], [Spend] )

Avg Plan Price =
DIVIDE (
    SUMX (
        fact_attribution,
        fact_attribution[credit] * RELATED ( dim_customer[is_customer] ) * RELATED ( dim_customer[mrr] )
    ),
    [Credited Customers]
)

Payback Months =
DIVIDE ( [CAC], [Avg Plan Price] )

Trial to Paid =
DIVIDE ( [Credited Customers], [Credited Trials] )
```

## Check your numbers

With the committed data, every figure should match `powerbi/data/kpi/channel_kpis.csv` for the
same model and channel:
- **Credited Customers** = `customers`
- **Credited Revenue** = `revenue`
- **CAC** = `cac`
- **ROAS** = `roas`

Across all channels, every model should show the same totals: 2,429 trials and 644 customers.
If a figure differs, check the relationships in BUILD_GUIDE step 4.
