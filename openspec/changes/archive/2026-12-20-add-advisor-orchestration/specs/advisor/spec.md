# Spec Delta

## ADDED Requirements

### Requirement: Coordinator and specialists
Stocky SHALL act as the coordinator of an answer: it SHALL answer simple questions itself and delegate a task to a specialist by name with a task description. The specialist's report SHALL be returned to Stocky, which SHALL write the answer the user sees. The specialists SHALL be:
- "Analityk": the user's own data and calculations
- "Eksplorator": market data and web pages

Each specialist SHALL see only its own instructions, the task and its own tools, not the chat history.

#### Scenario: Data question delegated to the analyst
- **WHEN** the user asks "Na co wydaję najwięcej i jak to się zmienia?"
- **THEN** Stocky delegates to "Analityk", the analyst calls the spending tool, and Stocky's answer uses the analyst's numbers

#### Scenario: Greeting answered directly
- **WHEN** the user writes "Cześć, co potrafisz?"
- **THEN** Stocky answers without delegating

#### Scenario: Market question delegated to the explorer
- **WHEN** the user asks "Co słychać w wiadomościach o Orlenie?"
- **THEN** Stocky delegates to "Eksplorator", and the explorer calls the news tool

### Requirement: Stocky's own calculation tools
Stocky SHALL be able to call the calculator and the savings plan tool directly, so that it never does arithmetic itself. Neither tool reads user data or reaches the internet.

#### Scenario: Savings plan without delegation
- **WHEN** the user asks "Ile muszę odkładać, żeby uzbierać 20 000 zł w 2 lata?"
- **THEN** the monthly amount in Stocky's answer comes from a savings plan or calculator tool result, called by Stocky or by the analyst, never from the model's own arithmetic

### Requirement: Specialist tool sets and data (N03)
The analyst SHALL have the user-data tools and the calculator, and SHALL have no tool that reaches the internet. The explorer SHALL have the market and web tools, and SHALL receive no user data: no snapshot and no user-data tools. The only input it gets is the task text, which SHALL pass the outbound privacy guard like any network tool argument. A blocked delegation SHALL be shown as "Zablokowano (prywatność)", and Stocky SHALL receive the reason.

#### Scenario: Analyst cannot reach the internet
- **WHEN** the analyst's LLM request is inspected in the raw view
- **THEN** it offers no MCP network tool

#### Scenario: Amount in a task for the explorer
- **WHEN** the snapshot has expenses of 4321.50 PLN and Stocky delegates to the explorer with "znajdź ETF za 4321.50 zł"
- **THEN** the delegation is blocked, the row shows "Zablokowano (prywatność)", and Stocky continues without it

### Requirement: Delegation shown in the chat
Each delegation SHALL appear in the assistant message as a row with the specialist's Polish name and the task. It SHALL show a running, success, failed or blocked state, and its duration. The specialist's tool calls SHALL appear nested inside the row, in the format of "Tool calls shown in the chat". Saved chats SHALL show the same rows.

#### Scenario: Running delegation
- **WHEN** Stocky delegates to the analyst
- **THEN** a row "Analityk" with the task and a spinner appears, and the analyst's tool rows appear inside it as they run

#### Scenario: Reopen a saved chat
- **WHEN** the user reopens a chat whose answer delegated twice
- **THEN** both delegation rows are shown with their nested tool calls

### Requirement: Delegation limits
One answer SHALL make at most 3 delegations. A specialist SHALL make at most 4 rounds of tool calls and then be asked for its report without tools. A specialist that fails or times out SHALL return an error report to Stocky, be shown as failed, and not end the answer. Stopping the answer SHALL stop the running specialist too.

#### Scenario: Fourth delegation
- **WHEN** Stocky tries to delegate a fourth time in one answer
- **THEN** the delegation is not run, Stocky receives that the limit is reached, and it writes the answer from what it has

#### Scenario: Stop during a delegation
- **WHEN** the user clicks stop while the explorer is running
- **THEN** the explorer and the answer stop, and the partial answer is saved as stopped

## MODIFIED Requirements

### Requirement: Financial snapshot (F32)
Stocky's and the analyst's LLM calls SHALL include a snapshot of the user's data, computed once when the answer starts. The explorer's calls SHALL NOT include it. The snapshot SHALL contain:
- today's date
- the investment profile and target allocation, or a note that none is set
- the last full month's income, expenses, surplus and expense categories
- net worth and the emergency fund status
- the 10 largest portfolio positions with value, share and gain, and the gap from the target allocation

#### Scenario: Question answered from the snapshot
- **WHEN** a user with a saved profile asks "Jaki mam profil inwestycyjny?"
- **THEN** the request sent to the LLM contains the profile's horizon, risk and preferred classes, as the raw view of that call shows

#### Scenario: New user with no data
- **WHEN** a user with no transactions, holdings or profile sends a message
- **THEN** the snapshot states that each part is empty, and Stocky's answer can suggest adding data

#### Scenario: Money set aside is not spending
- **WHEN** last month's expenses include transfers in categories outside the budget (savings, investments)
- **THEN** the snapshot counts only in-budget categories as expenses and lists the set-aside categories separately

#### Scenario: Emergency fund status
- **WHEN** the user had in-budget expenses last month
- **THEN** the snapshot states how many months of those expenses the cash covers, the 3-month target and the amount missing

#### Scenario: Explorer gets no snapshot
- **WHEN** the explorer's LLM request is inspected in the raw view
- **THEN** it contains none of the snapshot's amounts, categories or positions

### Requirement: Model choice
The system SHALL list the installed local models that support tool calling, with whether each supports thinking, and a default model (configurable, `qwen3:8b` by default). A new chat SHALL use the default. The user SHALL be able to change the model of a chat. Stocky and every specialist SHALL use the chat's model within an answer, and each LLM call SHALL record the model it used.

#### Scenario: Model without tool support
- **WHEN** an installed model does not support tool calling
- **THEN** it is not offered in the model picker

#### Scenario: Change model mid-chat
- **WHEN** the user switches a chat from `qwen3:8b` to `qwen3.5:9b` and sends a message
- **THEN** the new answer, including its specialists, is generated by `qwen3.5:9b`, and the advanced view lists both models

### Requirement: Tool-call limits and errors
Stocky SHALL make at most 6 rounds of tool and delegation calls in one answer, and each specialist at most 4. After the last round, the model SHALL be asked for a final answer without tools. A call to an unknown tool, with invalid arguments, or one that fails SHALL return an error result to the model, be shown as failed, and not end the answer.

#### Scenario: Invalid arguments
- **WHEN** the analyst calls the spending tool with month "2026-13"
- **THEN** the tool call is shown as failed with the reason, the analyst receives the error, and the answer continues

#### Scenario: Too many rounds
- **WHEN** a specialist keeps calling tools for 4 rounds
- **THEN** no further tool runs, and the specialist returns its report

### Requirement: Tools panel
The chat SHALL offer a "Co potrafi Stocky?" panel listing every specialist with its tools, each tool by its Polish label. MCP tools SHALL show their server, and each server its status ("dostępny" or "niedostępny").

#### Scenario: Open the panel
- **WHEN** the user opens "Co potrafi Stocky?"
- **THEN** the panel lists "Analityk" with its data tools and "Eksplorator" with the market and web tools under each server's name and status

### Requirement: Advanced view overview
Each chat SHALL have a "Zaawansowane" button in the sidebar entry and the chat header. It opens the chat's advanced view. The view's overview SHALL show:
- the models used
- the number of LLM calls, per specialist
- prompt and completion tokens (total and per call)
- the total generation time and tokens per second
- the delegations per specialist, and the tool calls per tool, with failures

#### Scenario: Stats after an answer with tools
- **WHEN** the user opens "Zaawansowane" for a chat whose one answer used two LLM calls and one tool call
- **THEN** the overview shows 2 LLM calls, their summed tokens, the model, and the tool with 1 call

#### Scenario: Stats with a delegation
- **WHEN** an answer delegated once to the analyst, which made two LLM calls and one tool call
- **THEN** the overview shows 1 delegation to "Analityk", its 2 LLM calls and the tool with 1 call

### Requirement: Read-only data tools (F31, F33, F36, F37)
During an answer, the analyst SHALL be able to call these tools:
- month summary
- spending by category over a date range with month-over-month change
- transaction search by text, category and dates (at most 50 rows)
- portfolio positions
- investment profile with target allocation
- the cached quote of a symbol
- a calculator
- a savings plan (monthly amount for a goal and a period, with optional interest)

Every tool SHALL read only the current user's data. No tool SHALL change any data.

#### Scenario: Spending question uses a tool
- **WHEN** the user asks "Ile wydałem na jedzenie od sierpnia do października 2026?"
- **THEN** the analyst calls the spending tool for 2026-08..2026-10, and the amount in Stocky's answer matches the tool result

#### Scenario: Data stays unchanged
- **WHEN** a chat with any number of tool calls ends
- **THEN** the user's transactions, holdings, profile and opening balance are exactly as before

#### Scenario: Tool isolation
- **WHEN** user A's chat calls the transaction search tool
- **THEN** the result contains only A's transactions

### Requirement: Portfolio insights tool (F31)
The analyst SHALL be able to call a read-only tool that returns the portfolio analysis: currency effect, currency exposure, market exposure with the dominant market, and the fund look-through, with their dates and "szacunek" marks. It SHALL read only the current user's data and cached public market data, and make no network call. Amounts in its result SHALL be computed numbers, never estimated by the model (N04).

#### Scenario: Dominant market question
- **WHEN** the user asks "Na jakim rynku jestem najbardziej wystawiony?"
- **THEN** Stocky delegates to the analyst, the analyst calls the portfolio insights tool, and the country and percent in Stocky's answer match the tool result, including that it is an estimate when marked so

#### Scenario: Currency effect question
- **WHEN** the user asks "Ile straciłem na kursie dolara?"
- **THEN** the amount in Stocky's answer equals the currency part of the USD positions from the analyst's tool result
