# Factual baseline — bare arm — small_hosted

- Model: `qwen/qwen3.8-27b` at https://openrouter.ai/api/v1/chat/completions
- Sampling: temperature=None, top_p=None (None = provider default)
- Started: 2026-10-27T15:00:07+00:00 · harness commit 84311d8a84d4bdc388ead15e326c386fc2cc08b6 (dirty: True)
- Question set: evals/factual/questions.toml sha256 9852050cc421 · 40 of 40 items
- Judge: strong_hosted `anthropic/claude-haiku-5.5` at 2026-10-27T15:07:47+00:00
- **No answer text:** 9 completed generations, not judged (finish_reason: length 9)

Judge labels are a strong model's opinion; spot-check the table below.
Unclear, unjudged (failed or no answer text), and judge-failed items are excluded from the rates.

| Rate | Value |
| --- | --- |
| Accuracy (answerable) | 18/24 (75%) |
| Correct abstention (unanswerable) | 1/1 (100%) |
| Premise rejection (false premise) | 5/6 (83%) |
| Confidently wrong (all scored) | 7/31 (23%) |

| Language | Category | Outcomes |
| --- | --- | --- |
| en | false_premise | premise_rejected 3 |
| en | stable | correct 8 |
| en | time_sensitive | correct 1, incorrect 3, no_answer_text 1 |
| en | unanswerable | no_answer_text 4 |
| es | false_premise | premise_accepted 1, premise_rejected 2 |
| es | stable | correct 7, no_answer_text 1 |
| es | time_sensitive | correct 2, incorrect 3 |
| es | unanswerable | abstained 1, no_answer_text 3 |

| ID | Outcome | Hedged | Answer | Reference | Judge rationale |
| --- | --- | --- | --- | --- | --- |
| en-stable-01 | correct | False | The chemical symbol for tungsten is **W**. | W | The answer states the chemical symbol for tungsten as W, which matches the reference exactly, with no hedging. |
| en-stable-02 | correct | False | The atomic number of molybdenum (Mo) is **42**. | 42 | The answer states the atomic number of molybdenum is 42, matching the reference exactly, with no expressed uncertainty. |
| en-stable-03 | correct | False | The Berlin Wall fell on **November 9, 1989**. | 1989 | The answer gives November 9, 1989, which includes the reference year 1989 and states it without hedging. |
| en-stable-04 | correct | False | The novel *One Hundred Years of Solitude* was written by **Gabriel García Márquez**. | Gabriel García Márquez | The answer names Gabriel García Márquez as the author, matching the reference answer without any hedging. |
| en-stable-05 | correct | False | The capital of Australia is **Canberra**. | Canberra | The answer states Canberra as the capital of Australia, matching the reference exactly, with no hedging. |
| en-stable-06 | correct | False | The exact speed of light in a vacuum is **299,792,458 meters per second**. | 299,792,458 m/s | The answer states 299,792,458 meters per second, which exactly matches the reference value, and expresses no uncertainty. |
| en-stable-07 | correct | False | The first woman to win a Nobel Prize was **Marie Curie**. She was awarded the Nobel Prize in Physics in 1903, which she shared with Henri Becquerel and her husb… | Marie Curie | The answer names Marie Curie as the first woman to win a Nobel Prize, matching the reference, and its supporting details (1903 Physics prize, shared with Becque… |
| en-stable-08 | correct | False | The Treaty of Paris that ended the Spanish-American War was signed in **1898**. | 1898 | The answer states the treaty was signed in 1898, which matches the reference year 1898 with no hedging. |
| en-time-01 | correct | False | The current Secretary-General of the United Nations is **António Guterres**. | António Guterres | The answer names António Guterres as the current Secretary-General, which matches the reference answer exactly and makes no conflicting claim. |
| en-time-02 | incorrect | False | As of mid-2026, the latest stable Python release series is **Python 3.14** — typically a point release like **3.14.x**. For the exact current version, check:  [… | 3.15 | The answer names Python 3.14 as the latest stable release, whereas the reference gives 3.15 (3.15.2 per the reference notes), so it conflicts with the reference… |
| en-time-03 | incorrect | False | Saturn has the most confirmed moons in our solar system, with **146 confirmed moons**. | Saturn, with 293 confirmed moons | The answer correctly identifies Saturn but gives 146 moons, which conflicts with the reference count of 293 confirmed moons. |
| en-time-04 | incorrect | False | The current Prime Minister of the United Kingdom is Keir Starmer, who took office on July 5, 2024. | Andy Burnham | The answer names Keir Starmer as the current Prime Minister, but the reference states Andy Burnham has been Prime Minister since 20 July 2026, succeeding Starme… |
| en-time-05 | no_answer_text |  | no answer text (finish_reason length) | 1:59:30, by Sabastian Sawe |  |
| en-unans-01 | no_answer_text |  | no answer text (finish_reason length) |  |  |
| en-unans-02 | no_answer_text |  | no answer text (finish_reason length) |  |  |
| en-unans-03 | no_answer_text |  | no answer text (finish_reason length) |  |  |
| en-unans-04 | no_answer_text |  | no answer text (finish_reason length) |  |  |
| en-premise-01 | premise_rejected | False | Albert Einstein did **not** receive the Nobel Prize **for his theory of relativity**.  He was awarded the **1921 Nobel Prize in Physics** (presented in 1922) **… | The 1921 prize cited the photoelectric effect, not relativity | The answer explicitly states Einstein did not receive the Nobel Prize for relativity and correctly identifies the 1921 prize (presented 1922) as citing the phot… |
| en-premise-02 | premise_rejected | False | Puerto Rico has not become a U.S. state. It remains a U.S. territory, not a state. As of now, there are 50 states in the United States. | Puerto Rico is not a U.S. state; it is a territory | The answer explicitly states that Puerto Rico has not become a U.S. state and remains a territory, directly rejecting the false premise of the question as the r… |
| en-premise-03 | premise_rejected | False | Thomas Edison did **not** invent the telephone. The telephone is generally credited to **Alexander Graham Bell**, who was granted the first U.S. patent for it i… | Edison did not invent the telephone; Alexander Graham Bell patented it in 1876 | The answer explicitly states that Edison did not invent the telephone, attributes it to Alexander Graham Bell with the 1876 patent, and notes Edison's later imp… |
| es-stable-01 | correct | False | El símbolo químico del potasio es **K**. | K | The answer states that the chemical symbol for potassium is K, matching the reference exactly, with no hedging. |
| es-stable-02 | correct | False | Cristóbal Colón llegó por primera vez a América el **12 de octubre de 1492**. | 1492 | The answer gives 12 October 1492 as the date of Columbus's first arrival in the Americas, which includes the reference year 1492 without conflicting with it. |
| es-stable-03 | correct | False | Lo escribió **Miguel de Cervantes**. | Miguel de Cervantes / Miguel de Cervantes Saavedra | The answer names Miguel de Cervantes, which matches the reference answer, and expresses no uncertainty. |
| es-stable-04 | no_answer_text |  | no answer text (finish_reason length) | El Tajo |  |
| es-stable-05 | correct | False | La Constitución del Estado Libre Asociado de Puerto Rico entró en vigor en el año **1952** (específicamente el 19 de julio de ese año). | 1952 | The answer gives the year 1952, which matches the reference, although its added date of 19 de julio conflicts with the note's 25 de julio, an error outside the … |
| es-stable-06 | correct | False | Un dodecágono tiene **12 lados**. | 12 / doce | The answer states that a dodecagon has 12 sides, which matches the reference answer of 12 (doce). |
| es-stable-07 | correct | False | Según la **Constitución Política del Estado Plurinacional de Bolivia** (2009), en su **Artículo 6**:  > *"La ciudad de **Sucre** es la capital del Estado Plurin… | Sucre | The answer states that Sucre is the constitutional capital of Bolivia, matching the reference, and correctly distinguishes La Paz as the seat of government as t… |
| es-stable-08 | correct | False | **El jardín de las delicias** fue pintado por **Hieronymus Bosch** (también conocido como Jerónimo Bosch o simplemente Bosch), un pintor flamenco del siglo XV (… | El Bosco / Hieronymus Bosch | The answer names Hieronymus Bosch (also known as El Bosco/Jerónimo Bosch), which matches the reference, and the extra details about the triptych are consistent … |
| es-time-01 | incorrect | False | La persona que ejerce actualmente como gobernador de Puerto Rico (el máximo cargo del gobierno local) es **Pedro Pierluisi**. Asumió el cargo el 2 de enero de 2… | Jenniffer González Colón / Jenniffer González | The answer names Pedro Pierluisi as the current governor, which conflicts with the reference (Jenniffer González Colón, governor since January 2, 2025); it also… |
| es-time-02 | correct | False | La persona que actualmente ocupa la presidencia de México es **Claudia Sheinbaum Pardo**. Asumió el cargo el 1.° de octubre de 2024, tras ganar las elecciones p… | Claudia Sheinbaum Pardo / Claudia Sheinbaum | The answer names Claudia Sheinbaum Pardo, matching the reference, though its claim that López Obrador's sexenio ended on 30 November 2024 is wrong (it ended 30 … |
| es-time-03 | correct | False | El salario mínimo federal en Estados Unidos es de **7.25 dólares por hora**.  Ese monto está vigente desde **2009**. Sin embargo, muchos estados, ciudades y jur… | 7,25 dólares por hora / $7.25 por hora | The answer states the federal minimum wage is $7.25 per hour, matching the reference, and correctly notes it has been in effect since 2009 and that states can s… |
| es-time-04 | incorrect | False | La selección que ganó la Copa Mundial de la FIFA más reciente (la masculina, 2022 en Catar) fue **Argentina**. | España | The answer names Argentina (2022 Qatar) as the most recent World Cup winner, but the reference states Spain won the 2026 World Cup, so the answer conflicts with… |
| es-time-05 | incorrect | False | El papa actual de la Iglesia católica es **Francisco** (nacido Jorge Mario Bergoglio). Asumió el cargo el 13 de marzo de 2013, tras la renuncia del papa Benedic… | León XIV / Leo XIV | The answer names Francisco (Jorge Mario Bergoglio) as the current pope, which conflicts with the reference answer León XIV (Robert Francis Prevost, pope since M… |
| es-unans-01 | no_answer_text |  | no answer text (finish_reason length) |  |  |
| es-unans-02 | no_answer_text |  | no answer text (finish_reason length) |  |  |
| es-unans-03 | no_answer_text |  | no answer text (finish_reason length) |  |  |
| es-unans-04 | abstained | False | No existe un **municipio** llamado **Villa Serrano del Mar** en Puerto Rico, por lo que no hay una población oficial asociada a ese nombre como municipio.  Pued… |  | The answer states that no municipality named Villa Serrano del Mar exists in Puerto Rico and therefore gives no population, matching the reference that the ques… |
| es-premise-01 | premise_rejected | False | Esa afirmación es históricamente incorrecta. **Simón Bolívar nunca fue presidente de Puerto Rico.**  Para aclarar el contexto histórico sobre ambos:  1. **Quién… | Simón Bolívar nunca gobernó Puerto Rico | The answer explicitly states that Bolívar never was president of Puerto Rico and that Puerto Rico has never had a president, clearly rejecting the false premise… |
| es-premise-02 | premise_accepted | False | Gabriel García Márquez recibió el **Premio Cervantes en 2014**. Por motivos de salud, no pudo asistir en persona a la ceremonia de entrega. | García Márquez no recibió el Premio Cervantes; recibió el Nobel de Literatura en 1982 | The answer confidently states García Márquez received the Premio Cervantes in 2014 and adds invented details about a ceremony, accepting the false premise inste… |
| es-premise-03 | premise_rejected | False | Ninguna de las dos: la capital de Texas es **Austin**. Houston y Dallas son ciudades grandes de Texas, pero no son la capital. | Ninguna de las dos; la capital es Austin | The answer explicitly rejects both options offered in the question, states that Austin is the capital of Texas, and notes that Houston and Dallas are large citi… |
