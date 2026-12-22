# Splits for the three sample bank transactions

Produced by the prototype from `00_assignment_brief.pdf` (the assignment PDF itself). All three splits were marked **VERIFIED** (lines add up to the cent; every cross-check passed).

## 2026-12-18  PAYPRO NET PAY  (-7,374.95)

Matched as: **Net pay (employees' take-home)**  |  Status: **VERIFIED**

| Account | Amount (USD) | Why |
|---|---:|---|
| Wages Expense | 9,700.00 | Total gross pay earned by all employees. This is what the company owes in wages, so it is the expense. |
| Federal Income Tax Payable | -870.00 | Held back from employees' pay for Federal income tax. The company still has to pay it to the IRS later, so it is recorded as money owed (negative). |
| Social Security Payable | -601.40 | Held back from employees' pay for Social Security. The company still has to pay it to the IRS later, so it is recorded as money owed (negative). |
| Medicare Payable | -140.65 | Held back from employees' pay for Medicare. The company still has to pay it to the IRS later, so it is recorded as money owed (negative). |
| State Income Tax Payable | -388.00 | Held back from employees' pay for State income tax. The company still has to pay it to the state later, so it is recorded as money owed (negative). |
| 401(k) Payable | -325.00 | Held back from employees' pay for 401(k) / retirement (employee). The company still has to pay it to the 401(k) provider later, so it is recorded as money owed (negative). |
| **Total** | **7,374.95** | Matches the bank withdrawal (7,374.95): yes |

## 2026-12-18  PAYPRO TAX  (-3,062.20)

Matched as: **All payroll taxes (withheld from employees + employer's own)**  |  Status: **VERIFIED**

| Account | Amount (USD) | Why |
|---|---:|---|
| Federal Income Tax Payable | 870.00 | Pays the Federal income tax that was held back from employees. This clears the amount owed that was recorded when net pay was processed (positive amount). |
| Social Security Payable | 601.40 | Pays the Social Security that was held back from employees. This clears the amount owed that was recorded when net pay was processed (positive amount). |
| Medicare Payable | 140.65 | Pays the Medicare that was held back from employees. This clears the amount owed that was recorded when net pay was processed (positive amount). |
| State Income Tax Payable | 388.00 | Pays the State income tax that was held back from employees. This clears the amount owed that was recorded when net pay was processed (positive amount). |
| Employer Social Security Tax Expense | 601.40 | The employer's own Social Security. It is not taken from employees: it is a company cost, so it is an expense. |
| Employer Medicare Tax Expense | 140.65 | The employer's own Medicare. It is not taken from employees: it is a company cost, so it is an expense. |
| FUTA Tax Expense | 58.20 | The employer's own Federal unemployment, FUTA. It is not taken from employees: it is a company cost, so it is an expense. |
| SUTA Tax Expense | 261.90 | The employer's own State unemployment, SUTA. It is not taken from employees: it is a company cost, so it is an expense. |
| **Total** | **3,062.20** | Matches the bank withdrawal (3,062.20): yes |

## 2026-12-22  RETIRE401 CONTRIBUTION  (-325.00)

Matched as: **401(k) employee contributions**  |  Status: **VERIFIED**

| Account | Amount (USD) | Why |
|---|---:|---|
| 401(k) Payable | 325.00 | Sends the 401(k) contributions held back from employees to the retirement provider. Clears 401(k) Payable. |
| **Total** | **325.00** | Matches the bank withdrawal (325.00): yes |
