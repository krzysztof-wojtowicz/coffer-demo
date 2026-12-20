# Glossary

One term, one meaning. Polish UI names are in parentheses.

| Term | Meaning |
|---|---|
| **User** | One person with an account who manages their own finances. |
| **Budget** | A user's income and expenses in one calendar month. |
| **Transaction** | One money flow on the user's account: date, amount (positive = income, negative = expense), description, category. |
| **Income / Expense** | A transaction that increases / decreases the user's funds. |
| **Category** | A label grouping transactions by purpose (food, transport, housing…). Every transaction has exactly one. Categories are global; "Inne" is the default; "Przelewy własne" (own transfers) and "Inwestycje" (investments) are outside the budget. |
| **Surplus** (nadwyżka) | Income minus expenses of the month in in-budget categories, when positive. The month tiles (income, expenses, balance) count all transactions and are not the surplus. The sum of monthly balances equals the sum of transactions. |
| **Savings rate** | Surplus divided by income of in-budget categories, in percent (one decimal); empty when that income is 0. |
| **Window average** | Average of the months before the selected one within the trend window (3, 6 or 12 months), skipping months with no income and no expenses. The selected month is compared against it. |
| **Savings goal** | An amount the user wants to collect by a date (not implemented). |
| **Asset / asset class** | Something the user owns, in one of the classes: `stock`, `etf`, `bond`, `cash`, `crypto`, `commodity`, `real_estate` (one list shared by portfolio and profile). |
| **Holding** (pozycja) | A specific asset in the portfolio with quantity, purchase price and date. |
| **Position** | Holdings with the same ticker (trimmed, case-insensitive), whatever their currency; a holding without a ticker is its own position. Shown as one collapsed row with PLN totals (quantity, cost, value, gain, share, average price). Computed in `analytics.portfolio`, returned as `positions` in the portfolio summary. |
| **Lot** | One holding inside a position: a single purchase with its date, quantity, price, cost, value and gain in its own currency. Edited and deleted on the lot, not on the position. |
| **Portfolio** | All of a user's holdings. |
| **Portfolio value** | Sum of all holdings at the last known price, in the base currency. |
| **Base currency** | The currency of all totals (PLN). |
| **Target allocation** | The share of each asset class suggested by the user's profile (horizon, risk, preferred classes); an illustrative table in `analytics.allocation`, not advice. |
| **Gap from target** | Current share minus target share of a class, in percentage points; the total gap is half the sum of absolute gaps, i.e. the part of the portfolio that would have to move. |
| **Investment profile** | The user's declared horizon, risk tolerance (low / medium / high) and preferred asset classes. |
| **Opportunity** | An asset matching the investment profile that the user doesn't hold yet. |
| **Monthly analysis** | The summaries for one month: expenses by category, income, surplus, change versus the previous month. |
| **Net worth** (majątek) | Cash on accounts plus portfolio value. Cash = opening balance (amount and date set by the user) plus transactions from that date on (inclusive) up to today, or from zero without an opening balance. `portfolio_complete` says whether every holding has a current price. |
| **Forecast** | An estimate of the month-end balance from transactions so far (F18, not done). |
| **Price job** | Refreshing quotes and FX rates into `market_quotes`: `make prices`, or an optional in-API thread (`COFFER_PRICE_REFRESH_MINUTES`, off by default). |
| **Currency effect** (efekt walutowy) | The part of the PLN gain of a foreign-currency position that comes from the exchange rate, not the price. Price part = quantity x (price now - purchase price) x today's rate; currency part = quantity x purchase price x (today's rate - rate on the purchase date). The two add up to the gain at historical cost. Lots without a purchase date are shown as "bez daty zakupu"; without a rate for that day, "brak kursu z dnia zakupu". Computed in `analytics.exposure`. |
| **Look-through** | Splitting funds into their top holdings, so the largest companies of the whole portfolio are listed with the funds they come through. Weights are percents of the whole portfolio; the rest is "pozostałe w funduszach" (fund value outside the top holdings), funds "brak danych o składzie" and other assets. |
| **"Szacunek"** (estimate) | Mark on market exposure taken from the built-in index table or the listing country, not from the company's own country. It carries the table's as-of date. |
| **Stocky** | The app's cockatoo mascot and the name of the AI assistant. |
| **Advisor** (Doradca) | The module and navbar tab (`/doradca`) with the chat with Stocky, run on a local LLM (Ollama). Read-only: it never changes user data. |
| **Coordinator** (koordynator) | Stocky's role in an answer: it answers simple questions itself and delegates the rest, then writes the answer the user sees from the specialists' reports. |
| **Specialist** (specjalista) | An agent Stocky delegates to, with its own prompt and tool subset and no chat history: "Analityk" (user data, calculations) and "Eksplorator" (market data, web). |
| **Delegation** (delegacja) | One `ask_analyst` / `ask_explorer` call: a task goes to a specialist and its report comes back. Shown as a row with the specialist's tool calls nested inside; at most 3 per answer. |
| **Tool call** | A request from the model to run one read-only function (month summary, transaction search, calculator…). Shown in the chat as a collapsible row with arguments, status, duration and result. |
| **Snapshot** | The compact summary of the user's data (profile, last full month, net worth, top positions) that starts every conversation, so Stocky can answer simple questions without tools. |
| **MCP server** | A separate process that offers tools to the model over the Model Context Protocol. Stocky uses `stockatoo-market` (ours, market data) and `fetch` (web pages), configured in `mcp_servers.json`. |
| **Privacy guard** | The check before every internet tool call that blocks arguments containing the user's data (identity, descriptions, amounts) or local addresses. Shown as "Zablokowano (prywatność)". Catches literal leaks only. |
| **Sources** (Źródła) | The list of pages an answer used, with a link and a date, built from internet tool calls. |
