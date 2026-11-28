# Pico versus nano: observed question comparison

Pico: **final-d12-s42**, step 2520. Nano: **final-d20-s42**, step 4980.
Both are pretrained base models with Peri-LN + RRRN and QK normalization on; no SFT.

Across 80 fixed questions: pico 36/80 (45.00%), nano 43/80 (53.75%). Both correct: 30; nano-only: 13; pico-only: 6; both wrong: 31.

The table selects the first ten nano-only successes in the frozen pool order. These are observed differences under one fixed prompt, not proof of a sudden emergence threshold.

| Question | Pico answer | Nano answer |
|---|---|---|
| What is the capital of Canada? | Toronto | Ottawa |
| What is the capital of Kenya? | Kisum | Nairobi |
| What is the capital of Argentina? | Rio de Janeiro | Buenos Aires |
| Which planet is known as the Red Planet? | Earth | Mars |
| How many sides does a triangle have? | 4 | 3 |
| Who wrote Romeo and Juliet? | Theologian | William Shakespeare |
| Who wrote Pride and Prejudice? | Charles Darwin | Jane Austen |
| Who was the first person to walk on the Moon? | John F. Kennedy | Neil Armstrong |
| In what year did World War I begin? | 1918 | 1914 |
| What is the currency of Japan? | The Japanese dollar | yen |

Full pairs and grades: [all_answers.csv](data/all_answers.csv). Raw generations: [responses.jsonl](data/responses.jsonl). Protocol and prompts: [protocol.json](data/protocol.json).

Pico's Delhi was conservatively accepted as shorthand for New Delhi. Neither model solved any of the 20 arithmetic questions in this Q/A format. The selected wins mainly concern factual recall; reading accuracy tied, and nano scored one fewer reasoning item. Different prompts could produce different answers.
