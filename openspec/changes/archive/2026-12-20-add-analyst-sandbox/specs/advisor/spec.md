# Spec Delta

## ADDED Requirements

### Requirement: Charts from code (F36)
The analyst SHALL be able to run a short Python program on the current user's data to produce a chart and a short text output. The data SHALL include transactions, holdings, monthly summaries, cached quotes and FX rates. No other specialist and not Stocky SHALL be able to run code. The chart SHALL appear in Stocky's message with the caption "Wykres wygenerowany przez Stocky'ego" and a "Pokaż kod" toggle that shows the program. Saved chats SHALL show the same charts.

#### Scenario: Custom chart
- **WHEN** the user asks "Pokaż moje wydatki na jedzenie tydzień po tygodniu w 2026"
- **THEN** the analyst runs a program, and Stocky's message shows a weekly chart with the caption and a "Pokaż kod" toggle

#### Scenario: Program fails and is fixed
- **WHEN** the analyst's first program raises an error
- **THEN** the analyst receives the end of the error, may run a corrected program within its round limit, and the failed run is shown as failed

#### Scenario: Only the analyst runs code
- **WHEN** the LLM requests of Stocky, the explorer and the legal advisor are inspected in the raw view
- **THEN** none of them offers the run-code tool

### Requirement: Sandbox isolation (N03)
Every program SHALL run in an isolated sandbox that:
- has no network access
- receives only the current user's data for that run, without e-mail, password, session tokens or database ids
- cannot read the database, the app's files or its configuration
- is limited to 20 seconds, 512 MB of memory, one CPU and a 1 MB chart

A program that exceeds a limit SHALL be stopped and shown as failed with the reason ("Przekroczono limit czasu", "Przekroczono limit pamięci").

#### Scenario: Program tries the internet
- **WHEN** a program tries to open a connection to any address
- **THEN** the connection fails inside the sandbox, and no data leaves the machine

#### Scenario: Endless loop
- **WHEN** a program runs an endless loop
- **THEN** it is stopped after 20 seconds, the call is shown as failed with "Przekroczono limit czasu", and the answer continues

#### Scenario: Memory hog
- **WHEN** a program allocates more than 512 MB
- **THEN** it is stopped, and the call is shown as failed with "Przekroczono limit pamięci"

#### Scenario: Only this user's data
- **WHEN** user A's analyst runs a program that lists all transactions
- **THEN** the output contains only A's transactions

### Requirement: Sandbox numbers are presentation only (N04)
Amounts in Stocky's answer text SHALL come from the data tools, not from a program's output. A program's computations SHALL serve only the chart and its text output.

#### Scenario: Amount in the text
- **WHEN** Stocky's answer with a chart states last month's food spending
- **THEN** that amount equals the spending tool's result, which the analyst called in the same answer

### Requirement: Unavailable sandbox (N08)
When the sandbox cannot run, because Docker is not running or the image is missing, the run-code tool SHALL NOT be offered. The tools panel SHALL show the tool as "niedostępny" with the reason ("Uruchom Dockera" or "Zbuduj obraz: `make sandbox-image`"), and the rest of the chat SHALL work.

#### Scenario: Docker not running
- **WHEN** Docker is stopped and the user asks for a custom chart
- **THEN** the analyst has no run-code tool, Stocky answers with the data tools and says a chart is not available right now, and the panel shows the tool as "niedostępny" with "Uruchom Dockera"

#### Scenario: Image missing
- **WHEN** Docker runs but the sandbox image has not been built
- **THEN** the run-code tool is not offered, and the panel shows "Zbuduj obraz: `make sandbox-image`"

### Requirement: Chart storage and deletion
Charts SHALL be stored with the tool call that produced them, and only their owner SHALL be able to open them; another user's chart SHALL return 404. Deleting a chat or the account SHALL delete its charts.

#### Scenario: Another user's chart
- **WHEN** user B requests the chart of user A's message
- **THEN** the response is 404

#### Scenario: Chat deleted
- **WHEN** the user deletes a chat with two charts
- **THEN** both charts are deleted

#### Scenario: Account deleted
- **WHEN** the user deletes their account
- **THEN** all their charts are deleted
