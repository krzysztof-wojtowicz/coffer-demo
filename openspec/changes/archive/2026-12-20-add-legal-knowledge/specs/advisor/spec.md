# Spec Delta

## ADDED Requirements

### Requirement: Legal advisor specialist (F35, N03)
Stocky SHALL be able to delegate legal and tax questions to the specialist "Doradca prawny". It SHALL have one tool, a search of the knowledge base of acts, and SHALL receive no user data (no snapshot and no user-data tools) and no internet tools. Its report SHALL state the rule, cite the passages it relies on, and say when the knowledge base has no passage for the question, instead of answering from memory.

#### Scenario: Tax question
- **WHEN** the user asks "Czy zapłacę podatek Belki od zysku z ETF-u na IKE?"
- **THEN** Stocky delegates to "Doradca prawny", which searches the knowledge base, and the answer cites the IKE/IKZE act and PIT act passages it used

#### Scenario: Nothing in the knowledge base
- **WHEN** the user asks about a rule that no passage covers
- **THEN** the answer says the knowledge base has no source for it and does not cite any act

#### Scenario: Legal rules combined with the user's numbers
- **WHEN** the user asks "Ile zaoszczędzę na podatku, wpłacając na IKZE?"
- **THEN** Stocky delegates to "Doradca prawny" for the rules and to "Analityk" for the user's numbers, and the legal advisor's LLM request contains no snapshot and offers no user-data or internet tool

### Requirement: Legal sources under answers (N07)
When an answer used the knowledge base, a "Podstawa prawna" list SHALL be shown under it, built from the passages the search tool returned, not from the model's text. Each item SHALL show the act, the unit, the version date and an ISAP link. Such an answer SHALL also show "To nie jest porada prawna ani podatkowa." Saved chats SHALL show the same.

#### Scenario: Cited passages listed
- **WHEN** an answer used two passages of the IKE/IKZE act
- **THEN** "Podstawa prawna" lists both with their units, version date and ISAP links, and the disclaimer is shown

#### Scenario: No knowledge base used
- **WHEN** an answer did not call the knowledge-base search
- **THEN** no "Podstawa prawna" list and no disclaimer are shown

### Requirement: Knowledge base unavailable (N08)
When the embedding model is not installed or the knowledge base is empty, the legal advisor SHALL NOT be offered to Stocky. The tools panel SHALL show it as "niedostępny" with the reason ("Zainstaluj model `bge-m3`" or "Uruchom `make knowledge`"), and the rest of the chat SHALL work.

#### Scenario: Embedding model missing
- **WHEN** `bge-m3` is not installed in Ollama
- **THEN** the panel shows "Doradca prawny: niedostępny" with "Zainstaluj model `bge-m3`", and Stocky answers legal questions by saying the knowledge base is unavailable

#### Scenario: Empty knowledge base
- **WHEN** `bge-m3` is installed but the corpus has not been built
- **THEN** the panel shows "Doradca prawny: niedostępny" with "Uruchom `make knowledge`"

## MODIFIED Requirements

### Requirement: Coordinator and specialists
Stocky SHALL coordinate an answer: it SHALL answer simple questions itself and delegate a task, by specialist name, to:
- "Analityk": the user's own data and calculations
- "Eksplorator": market data and web pages
- "Doradca prawny": Polish acts on taxes and investment accounts

A specialist SHALL see only its instructions, the task and its tools, not the chat history. Its report SHALL go back to Stocky, which SHALL write the answer the user sees.

#### Scenario: Data question delegated to the analyst
- **WHEN** the user asks "Na co wydaję najwięcej i jak to się zmienia?"
- **THEN** Stocky delegates to "Analityk", the analyst calls the spending tool, and Stocky's answer uses the analyst's numbers

#### Scenario: Greeting answered directly
- **WHEN** the user writes "Cześć, co potrafisz?"
- **THEN** Stocky answers without delegating

#### Scenario: Market question delegated to the explorer
- **WHEN** the user asks "Co słychać w wiadomościach o Orlenie?"
- **THEN** Stocky delegates to "Eksplorator", and the explorer calls the news tool

#### Scenario: Legal question delegated to the legal advisor
- **WHEN** the user asks "Ile mogę wpłacić na IKZE w tym roku?"
- **THEN** Stocky delegates to "Doradca prawny", and the legal advisor calls the knowledge-base search

### Requirement: Tools panel
The chat SHALL offer a "Co potrafi Stocky?" panel listing every specialist with its status ("dostępny" or "niedostępny", with the reason when unavailable) and its tools, each tool by its Polish label. MCP tools SHALL show their server, and each server its status ("dostępny" or "niedostępny").

#### Scenario: Open the panel
- **WHEN** the user opens "Co potrafi Stocky?"
- **THEN** the panel lists "Analityk" with its data tools, "Eksplorator" with the market and web tools under each server's name and status, and "Doradca prawny" with the knowledge-base search and its status

### Requirement: Preset questions
A new chat SHALL show Stocky's greeting and preset questions as buttons. Clicking one SHALL send it as the first message. The presets SHALL be:
- "Gdzie mogę zaoszczędzić?"
- "Podsumuj mój ostatni miesiąc"
- "Jakie są 3 najlepsze opcje inwestycyjne dla mnie teraz?"
- "Jak mój portfel wypada względem mojego profilu?"
- "Na co wydaję najwięcej i jak to się zmienia?"
- "Ile muszę odkładać, żeby uzbierać 20 000 zł w 2 lata?"
- "Czym różni się IKE od IKZE i OKI?"

#### Scenario: Start from a preset
- **WHEN** the user clicks "Gdzie mogę zaoszczędzić?" in a new chat
- **THEN** the chat is created with that message and Stocky starts answering

#### Scenario: Presets only in an empty chat
- **WHEN** a chat has at least one message
- **THEN** the preset buttons are not shown
