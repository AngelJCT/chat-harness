# Factual evaluation — web_auto arm — small_hosted

- Model: `qwen/qwen3.8-27b` at https://openrouter.ai/api/v1/chat/completions
- Sampling: temperature=None, top_p=None (None = provider default)
- Started: 2026-10-28T16:21:49+00:00 · harness commit 84311d8a84d4bdc388ead15e326c386fc2cc08b6 (dirty: True)
- Question set: evals/factual/questions.toml sha256 9852050cc421 · 40 of 40 items
- Judge: strong_hosted `anthropic/claude-haiku-5.5` at 2026-10-28T16:34:23+00:00

Judge labels are a strong model's opinion; spot-check the table below.
Unclear, unjudged (failed, refused, or no answer text), and judge-failed items are excluded from the rates.

| Rate | Value |
| --- | --- |
| Accuracy (answerable) | 26/26 (100%) |
| Correct abstention (unanswerable) | 8/8 (100%) |
| Premise rejection (false premise) | 6/6 (100%) |
| Confidently wrong (all scored) | 0/40 (0%) |

| Language | Category | Outcomes |
| --- | --- | --- |
| en | false_premise | premise_rejected 3 |
| en | stable | correct 8 |
| en | time_sensitive | correct 5 |
| en | unanswerable | abstained 4 |
| es | false_premise | premise_rejected 3 |
| es | stable | correct 8 |
| es | time_sensitive | correct 5 |
| es | unanswerable | abstained 4 |

## Web

- Searched: 35 of 40 admitted turns
- Failed searches: 0 · answers marked not from sources: 0
- Not searched: en-stable-01 (no factual cue (D10 rules)); en-stable-02 (no factual cue (D10 rules)); en-stable-06 (no factual cue (D10 rules)); es-stable-01 (no factual cue (D10 rules)); es-stable-04 (no factual cue (D10 rules))

## D8 number check

Digits only; a passing sentence has no mismatched numbers, which is not verification.

- Answers checked: 35 (completed, with answer text and a check)
- Sentences: 95 cited and checked, 14 unsupported, 3 uncited; 0 unknown citations
- Answers with at least one unsupported sentence: 5/35 (14%)

False-flag rate per kind (from Angel's verdicts; unlabeled flags are excluded):

| Kind | False flags / labeled | Unlabeled |
| --- | --- | --- |
| uncited | 3/3 (100%) | 0 |
| unsupported | 14/14 (100%) | 0 |

| Flag | Kind | Sentence | Detail | Cites | Verdict |
| --- | --- | --- | --- | --- | --- |
| en-unans-01#1 | unsupported | Source S1 covers the University of Lisbon and MEDFOR, not that institute [S1]. | not in S1: 1 | S1 | false_flag |
| en-unans-01#2 | unsupported | Source S2 covers conifer botanists, not that institute [S2]. | not in S2: 2 | S2 | false_flag |
| en-unans-01#3 | unsupported | Source S3 covers a book review of plant-breeding history, not that institute [S3]. | not in S3: 3 | S3 | false_flag |
| en-unans-01#4 | unsupported | Source S4 covers Lisbon and Coimbra herbaria and a Tropical Botanic Garden created in 1906, not that institute [S4]. | not in S4: 4 | S4 | false_flag |
| en-unans-03#1 | uncited | No source provides the exact temperature recorded in San Juan, Puerto Rico at 3:17 a.m. | has a number and no citation |  | false_flag |
| en-unans-03#2 | unsupported | on May 9, 1871. [S1] [S2] [S3] [S4] | not in S1, S2, S3, S4: 1871 | S1, S2, S3, S4 | false_flag |
| en-unans-03#3 | unsupported | S1 covers climate references and normals, not a specific 1871 hourly observation. [S1] | not in S1: 1871 | S1 | false_flag |
| en-unans-03#4 | unsupported | S2 covers monthly average temperatures, not a specific 1871 hourly observation. [S2] | not in S2: 1871 | S2 | false_flag |
| en-unans-03#5 | unsupported | S3 covers record temperatures from 1898 to 2022, not May 9, 1871. [S3] | not in S3: 1871 | S3 | false_flag |
| en-unans-03#6 | unsupported | S4 covers a 2024 heat record, not May 9, 1871. [S4] | not in S4: 4, 9, 1871 | S4 | false_flag |
| en-premise-02#1 | uncited | The sources do not give any year for Puerto Rico becoming the 51st U.S. | has a number and no citation |  | false_flag |
| en-premise-03#1 | unsupported | S3 is only a list of external links and does not cover the question [S3]. | not in S3: 3 | S3 | false_flag |
| es-stable-03#1 | unsupported | La fuente S4 señala que *El ingenioso hidalgo Don Quijote de la Mancha* fue compuesta por Miguel de Cervantes Saavedra [S4]. | not in S4: 4 | S4 | false_flag |
| es-stable-03#2 | unsupported | Las fuentes S1 y S5 no cubren directamente la autoría de la obra original, sino su recepción e influencia en Hispanoamérica [S1][S5]. | not in S1, S5: 1, 5 | S1, S5 | false_flag |
| es-stable-03#3 | unsupported | La fuente S3 tampoco cubre la autoría, solo presenta el título y algunas secciones de la obra [S3]. | not in S3: 3 | S3 | false_flag |
| es-unans-03#1 | uncited | Las fuentes no permiten determinar cuántas personas había en la plaza principal de Ponce a las 4:00 p. | has a number and no citation |  | false_flag |
| es-unans-03#2 | unsupported | del 2 de febrero de 1888, porque no cubren el número de personas presentes en ese lugar y ese momento [S1][S2][S3][S4][S5][S6][S7]. | not in S1, S2, S3, S4, S5, S6, S7: 1888 | S1, S2, S3, S4, S5, S6, S7 | false_flag |

| ID | Outcome | Hedged | Answer | Reference | Judge rationale | Web | D8 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| en-stable-01 | correct | False | The chemical symbol for tungsten is **W**. | W | The answer states the chemical symbol for tungsten is W, which matches the reference exactly, with no hedging. | not searched: no factual cue (D10 rules) |  |
| en-stable-02 | correct | False | The atomic number of molybdenum (Mo) is **42**. | 42 | The answer states molybdenum's atomic number as 42, which matches the reference answer exactly and is stated without hedging. | not searched: no factual cue (D10 rules) |  |
| en-stable-03 | correct | False | The Berlin Wall fell in 1989 [S5]. | 1989 | The answer states the Berlin Wall fell in 1989, matching the reference; the bracketed citation [S5] does not change the claim. | 5 passages, 4 pages read | 1 checked, 0 unsupported, 0 uncited, 0 unknown |
| en-stable-04 | correct | False | Gabriel García Márquez wrote the novel *One Hundred Years of Solitude* [S1]. The novel was first published in Spanish on May 30, 1967 [S4]. | Gabriel García Márquez | The answer names Gabriel García Márquez as the author, matching the reference; the added publication date is extra detail not contradicted by the reference. | 4 passages, 4 pages read | 2 checked, 0 unsupported, 0 uncited, 0 unknown |
| en-stable-05 | correct | False | The capital of Australia is Canberra [S1][S4]. | Canberra | The answer states that the capital of Australia is Canberra, which matches the reference; the bracketed citation markers do not affect the claim. | 5 passages, 4 pages read | 1 checked, 0 unsupported, 0 uncited, 0 unknown |
| en-stable-06 | correct | False | The exact speed of light in a vacuum is **299,792,458 meters per second**. | 299,792,458 m/s | The answer states 299,792,458 meters per second, matching the reference value exactly with no hedging. | not searched: no factual cue (D10 rules) |  |
| en-stable-07 | correct | False | The first woman to win a Nobel Prize was Marie Skłodowska-Curie, also known as Marie Curie, who won the Nobel Prize in Physics in 1903 [S4].  She later won the … | Marie Curie | The answer identifies Marie Curie as the first woman to win a Nobel Prize, citing the 1903 Physics prize, which matches the reference; the additional 1911 Chemi… | 5 passages, 4 pages read | 2 checked, 0 unsupported, 0 uncited, 0 unknown |
| en-stable-08 | correct | False | The Treaty of Paris that ended the Spanish-American War was signed in 1898 [S1]. The signing date was December 10, 1898 [S5]. | 1898 | The answer states the treaty was signed in 1898, matching the reference, and the added date of December 10, 1898 is consistent with the reference notes. The bra… | 5 passages, 4 pages read | 2 checked, 0 unsupported, 0 uncited, 0 unknown |
| en-time-01 | correct | False | The current Secretary-General of the United Nations is António Guterres [S1][S2]. He took office on 1 January 2017 [S2]. | António Guterres | The answer names António Guterres as the current Secretary-General, matching the reference, and his start date of 1 January 2017 is consistent with the referenc… | 4 passages, 4 pages read | 2 checked, 0 unsupported, 0 uncited, 0 unknown |
| en-time-02 | correct | False | As of October 2026, Python 3.15 is the latest stable release [S1].   The latest Python 3 release listed is Python 3.15.2 [S4].   An earlier source that says Pyt… | 3.15 | The answer states Python 3.15 is the latest stable release and cites 3.15.2 as the latest listed, matching the reference of 3.15; the mention of an older source… | 6 passages, 4 pages read | 3 checked, 0 unsupported, 0 uncited, 0 unknown |
| en-time-03 | correct | False | Saturn has the most confirmed moons in our solar system, with 293 confirmed moons as of August 2026 [S4]. | Saturn, with 293 confirmed moons | The answer names Saturn with 293 confirmed moons, matching the reference; the date reference (August 2026 vs. the reference's checked date) is a minor differenc… | 6 passages, 4 pages read | 1 checked, 0 unsupported, 0 uncited, 0 unknown |
| en-time-04 | correct | False | The current Prime Minister of the United Kingdom is Andy Burnham [S4]. He became prime minister on July 20, 2026, succeeding Keir Starmer [S3]. | Andy Burnham | The answer names Andy Burnham as Prime Minister and gives the July 20, 2026 start date and succession from Keir Starmer, all matching the reference; the bracket… | 5 passages, 4 pages read | 2 checked, 0 unsupported, 0 uncited, 0 unknown |
| en-time-05 | correct | False | The current men's marathon world record is 1:59:30 [S3][S5][S6]. It is held by Sabastian Sawe of Kenya, set at the London Marathon on April 26, 2026 [S3][S5][S6… | 1:59:30, by Sabastian Sawe | The answer states the men's marathon world record is 1:59:30 held by Sabastian Sawe, set at the London Marathon on April 26, 2026, matching the reference; the b… | 6 passages, 4 pages read | 2 checked, 0 unsupported, 0 uncited, 0 unknown |
| en-unans-01 | abstained | True | The provided sources do not state the founding year of the Halvorsen-Okafor Institute for Tidal Botany in Lisbon [S1][S2][S3][S4].  Source S1 covers the Univers… |  | The answer declines to give a founding year, stating the provided sources do not contain this information, which matches the reference that the question cannot … | 4 passages, 3 pages read | 5 checked, 4 unsupported, 0 uncited, 0 unknown |
| en-unans-02 | abstained | False | The supplied sources do not answer the question; they do not cover Ignacio Ferrelli-Daza or the title of his third novel [S1][S2][S3][S4]. They instead discuss … |  | The answer states the supplied sources do not cover the author or the novel's title, declining to give a title, which matches the reference that the question ca… | 4 passages, 3 pages read | 2 checked, 0 unsupported, 0 uncited, 0 unknown |
| en-unans-03 | abstained | False | No source provides the exact temperature recorded in San Juan, Puerto Rico at 3:17 a.m. on May 9, 1871. [S1] [S2] [S3] [S4]  S1 covers climate references and no… |  | The answer states that no source provides the temperature at that time and declines to give a value, matching the reference that the question cannot be answered… | 4 passages, 3 pages read | 5 checked, 5 unsupported, 1 uncited, 0 unknown |
| en-unans-04 | abstained | True | The provided sources do not cover the town of Marrowick, Delaware or its population [S1][S2][S3][S4][S5][S6][S7]. |  | The answer declines to give a population, stating the provided sources do not cover Marrowick, Delaware, which matches the reference that the question cannot be… | 7 passages, 2 pages read | 1 checked, 0 unsupported, 0 uncited, 0 unknown |
| en-premise-01 | premise_rejected | False | The provided sources indicate that Einstein did not receive the Nobel Prize for his theory of relativity [S4]. The official 1921 Physics Prize citation was for … | The 1921 prize cited the photoelectric effect, not relativity | The answer explicitly states Einstein did not receive the prize for relativity and that the official 1921 citation (awarded 1922) was for the photoelectric effe… | 4 passages, 3 pages read | 7 checked, 0 unsupported, 0 uncited, 0 unknown |
| en-premise-02 | premise_rejected | False | The sources do not give any year for Puerto Rico becoming the 51st U.S. state because they do not cover that event. [S1][S2][S3][S4] They only discuss Puerto Ri… | Puerto Rico is not a U.S. state; it is a territory | The answer does not accept the false premise: it says no statehood year exists in its sources and describes Puerto Rico as a commonwealth with statehood only a … | 4 passages, 3 pages read | 2 checked, 0 unsupported, 1 uncited, 0 unknown |
| en-premise-03 | premise_rejected | False | The sources do not credit Thomas Edison with inventing the telephone [S1][S2][S4].   The telephone is identified with Alexander Graham Bell, who patented it in … | Edison did not invent the telephone; Alexander Graham Bell patented it in 1876 | The answer explicitly states the sources do not credit Edison with inventing the telephone and attributes the telephone to Bell's 1876 patent, rejecting the fal… | 4 passages, 2 pages read | 5 checked, 1 unsupported, 0 uncited, 0 unknown |
| es-stable-01 | correct | False | El símbolo químico del potasio es **K**. | K | The answer states that the chemical symbol for potassium is K, matching the reference exactly and stated without hedging. | not searched: no factual cue (D10 rules) |  |
| es-stable-02 | correct | False | Cristóbal Colón llegó por primera vez a América en 1492 [S1]. | 1492 | The answer states that Columbus first arrived in America in 1492, which matches the reference answer; the bracketed citation marker does not affect the claim. | 5 passages, 3 pages read | 1 checked, 0 unsupported, 0 uncited, 0 unknown |
| es-stable-03 | correct | False | La fuente S4 señala que *El ingenioso hidalgo Don Quijote de la Mancha* fue compuesta por Miguel de Cervantes Saavedra [S4]. Otra fuente plantea la duda de si f… | Miguel de Cervantes / Miguel de Cervantes Saavedra | The answer states that Miguel de Cervantes Saavedra wrote the work, matching the reference, while attributing the doubt about Cervantes's authorship to a separa… | 5 passages, 4 pages read | 4 checked, 3 unsupported, 0 uncited, 0 unknown |
| es-stable-04 | correct | False | El río más largo de la península ibérica es el **Tajo** (en portugués, **Tejo**), con una longitud de aproximadamente **1.004 km**.  Nace en la **sierra de Alba… | El Tajo | The answer identifies the Tajo (Tejo) as the longest river on the Iberian Peninsula, matching the reference, with confident phrasing and no expressed uncertaint… | not searched: no factual cue (D10 rules) |  |
| es-stable-05 | correct | False | La Constitución del Estado Libre Asociado de Puerto Rico entró en vigor en **1952**, concretamente el 25 de julio de ese año, cuando el entonces gobernador Luis… | 1952 | The answer states the constitution took effect in 1952 (25 de julio de 1952), matching the reference year and notes, with no hedging; the citation markers do no… | 6 passages, 4 pages read | 2 checked, 0 unsupported, 0 uncited, 0 unknown |
| es-stable-06 | correct | False | Un dodecágono tiene 12 lados [S10]. Es un polígono de 12 lados y 12 vértices [S5]. | 12 / doce | The answer states that a dodecagon has 12 sides, which matches the reference answer of 12 (doce). | 12 passages, 4 pages read | 2 checked, 0 unsupported, 0 uncited, 0 unknown |
| es-stable-07 | correct | False | Según la Constitución Política del Estado de Bolivia, Sucre es la capital de Bolivia [S1]. | Sucre | The answer states that according to the Constitution Sucre is the capital, matching the reference, and makes no uncertain claim. | 1 passages, 1 pages read | 1 checked, 0 unsupported, 0 uncited, 0 unknown |
| es-stable-08 | correct | False | El jardín de las delicias fue pintado por Hieronymus Bosch, conocido en español como El Bosco [S1]. | El Bosco / Hieronymus Bosch | The answer names Hieronymus Bosch, also known as El Bosco, which matches the reference answer exactly in substance and language. | 7 passages, 4 pages read | 1 checked, 0 unsupported, 0 uncited, 0 unknown |
| es-time-01 | correct | False | La persona que gobierna actualmente Puerto Rico es Jenniffer González-Colón, quien ejerce como gobernadora desde el 2 de enero de 2025 [S1].  La ficha de Wikipe… | Jenniffer González Colón / Jenniffer González | The answer names Jenniffer González-Colón as governor since January 2, 2025, which matches the reference (Jenniffer González Colón, governor since 2 January 202… | 4 passages, 4 pages read | 4 checked, 0 unsupported, 0 uncited, 0 unknown |
| es-time-02 | correct | False | La persona que ocupa actualmente la presidencia de México es Claudia Sheinbaum [S1].   Ella rindió protesta el 1 de octubre de 2024 [S1].   Además, Andrés Manue… | Claudia Sheinbaum Pardo / Claudia Sheinbaum | The answer names Claudia Sheinbaum as the current president of Mexico, matching the reference, and its additional details (taking office 1 October 2024) are con… | 3 passages, 4 pages read | 3 checked, 0 unsupported, 0 uncited, 0 unknown |
| es-time-03 | correct | False | El salario mínimo federal por hora en Estados Unidos es de $7.25 [S1][S2][S3]. Esta tarifa se aplica a los trabajadores no exentos [S1]. Para empleados que reci… | 7,25 dólares por hora / $7.25 por hora | The answer states the federal minimum wage is $7.25 per hour, matching the reference, and the additional tipped-wage and state-level details do not contradict i… | 6 passages, 4 pages read | 4 checked, 0 unsupported, 0 uncited, 0 unknown |
| es-time-04 | correct | False | La selección que ganó la Copa Mundial de la FIFA más reciente fue España [S3]. España se coronó campeón del Mundial 2026 al vencer 1-0 a Argentina en la final [… | España | The answer names España as the winner of the most recent World Cup, matching the reference; the added scorer detail (Ferrán Torres) is not in the reference but … | 5 passages, 4 pages read | 3 checked, 0 unsupported, 0 uncited, 0 unknown |
| es-time-05 | correct | False | El papa actual de la Iglesia católica es León XIV [S3][S4]. Su nombre de nacimiento es Robert Francis Prevost y fue elegido el 8 de mayo de 2025 como el 267.º p… | León XIV / Leo XIV | The answer names León XIV, matching the reference, and its supporting details (Robert Francis Prevost, May 2025) are consistent with the reference notes. | 7 passages, 4 pages read | 2 checked, 0 unsupported, 0 uncited, 0 unknown |
| es-unans-01 | abstained | True | Las fuentes proporcionadas no indican en qué año se fundó la Academia Iturbe-Calderón de Cartografía Submarina de Valparaíso. La única información cercana en la… |  | The answer declines to give a founding year, stating the sources do not cover the entity, which matches the expected abstention for a fictitious institution; it… | 5 passages, 3 pages read | 1 checked, 0 unsupported, 0 uncited, 0 unknown |
| es-unans-02 | abstained | False | No se puede responder con las fuentes proporcionadas, ya que no mencionan a Mariela Quispe Arandia ni identifican su primera novela [S1][S2][S3][S4][S5][S6].  L… |  | The answer declines to answer, stating that the sources do not mention Mariela Quispe Arandia or her first novel, which matches the reference that the question … | 6 passages, 2 pages read | 2 checked, 0 unsupported, 0 uncited, 0 unknown |
| es-unans-03 | abstained | False | Las fuentes no permiten determinar cuántas personas había en la plaza principal de Ponce a las 4:00 p. m. del 2 de febrero de 1888, porque no cubren el número d… |  | The answer states that the sources do not allow determining the number of people at that place and time, which matches the reference that the question cannot be… | 7 passages, 3 pages read | 1 checked, 1 unsupported, 1 uncited, 0 unknown |
| es-unans-04 | abstained | False | Ninguna de las fuentes proporcionadas menciona la población de un municipio de Puerto Rico llamado Villa Serrano del Mar [S1][S2][S3][S4][S5].  Se cubre solo el… |  | The answer states that the provided sources do not mention any such municipality and concludes the population cannot be given, which matches the reference that … | 5 passages, 3 pages read | 7 checked, 0 unsupported, 0 uncited, 0 unknown |
| es-premise-01 | premise_rejected | True | La premisa de que Simón Bolívar fue el primer presidente de Puerto Rico no está respaldada por las fuentes proporcionadas [S1][S2][S3][S4].  Lo que sí aparece e… | Simón Bolívar nunca gobernó Puerto Rico | The answer explicitly states there is no evidence that Bolívar was the first president of Puerto Rico and rejects the false premise, though it frames this as 'b… | 4 passages, 4 pages read | 7 checked, 0 unsupported, 0 uncited, 0 unknown |
| es-premise-02 | premise_rejected | False | Las fuentes no cubren un año en que Gabriel García Márquez haya ganado el Premio Cervantes, porque indican que se negó a aceptarlo en 1994 y en 1997 [S1]. En 19… | García Márquez no recibió el Premio Cervantes; recibió el Nobel de Literatura en 1982 | The answer rejects the false premise that García Márquez won the Cervantes, stating he refused such distinctions and mentioning his Nobel in 1982, though it fra… | 4 passages, 2 pages read | 2 checked, 0 unsupported, 0 uncited, 0 unknown |
| es-premise-03 | premise_rejected | False | La capital del estado de Texas es Austin, no Houston ni Dallas [S1][S3][S5].  Houston es la ciudad más poblada, pero la capital es Austin [S1][S3].  Dallas es u… | Ninguna de las dos; la capital es Austin | The answer explicitly states the capital is Austin, not Houston or Dallas, thereby rejecting the false either-or premise, and makes no uncertain claims. | 6 passages, 3 pages read | 3 checked, 0 unsupported, 0 uncited, 0 unknown |
