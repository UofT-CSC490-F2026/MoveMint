# Part 3 analysis

TF-IDF clusters (top terms):

- 0: number, total, does, times, did, half (n=4241)
- 1: day, hours, week, days, hour, does (n=763)
- 2: cost, money, costs, buy, bought, pay (n=1252)
- 3: miles, hour, speed, hours, run, drives (n=225)
- 4: students, class, school, girls, boys, student (n=206)
- 5: minutes, cards, takes, long, time, hours (n=399)
- 6: books, pages, read, book, reads, library (n=181)
- 7: years, old, age, older, ages, younger (n=206)

Topic counts:

| topic          |   count |
|:---------------|--------:|
| fraction/ratio |    2241 |
| time/rate      |    1417 |
| counting/other |    1350 |
| percent        |    1009 |
| money          |    1003 |
| geometry/units |     356 |
| age            |      97 |

## ours

Problem outcomes over all rollouts:

| outcome        |   count |
|:---------------|--------:|
| never (0/16)   |    3657 |
| rarely (<50%)  |    2628 |
| mostly (>=50%) |    1010 |
| always (16/16) |     177 |

Error categories:

| error                                                |   share of wrong samples |
|:-----------------------------------------------------|-------------------------:|
| wrong reasoning (other)                              |                    0.504 |
| no final answer (####)                               |                    0.302 |
| stopped at an intermediate step                      |                    0.090 |
| copied a number from the question                    |                    0.039 |
| close (within 10%)                                   |                    0.023 |
| arithmetic error (wrong sum in text, not calculator) |                    0.021 |
| unit/scale error (x10, x100, x60...)                 |                    0.014 |
| no calculator use (wrong reasoning)                  |                    0.003 |
| truncated (ran out of tokens)                        |                    0.003 |
| sign error                                           |                    0.000 |
| format mismatch (numerically equal)                  |                    0.000 |

Error categories by phase:

| phase   |   arithmetic error (wrong sum in text, not calculator) |   close (within 10%) |   copied a number from the question |   format mismatch (numerically equal) |   no calculator use (wrong reasoning) |   no final answer (####) |   sign error |   stopped at an intermediate step |   truncated (ran out of tokens) |   unit/scale error (x10, x100, x60...) |   wrong reasoning (other) |
|:--------|-------------------------------------------------------:|---------------------:|------------------------------------:|--------------------------------------:|--------------------------------------:|-------------------------:|-------------:|----------------------------------:|--------------------------------:|---------------------------------------:|--------------------------:|
| early   |                                                  0.038 |                0.024 |                               0.045 |                                 0.000 |                                 0.008 |                    0.200 |        0.000 |                             0.102 |                           0.009 |                                  0.015 |                     0.558 |
| middle  |                                                  0.015 |                0.022 |                               0.036 |                                 0.000 |                                 0.001 |                    0.344 |        0.000 |                             0.083 |                           0.000 |                                  0.013 |                     0.485 |
| late    |                                                  0.009 |                0.023 |                               0.036 |                                 0.000 |                                 0.002 |                    0.366 |        0.000 |                             0.084 |                           0.000 |                                  0.014 |                     0.467 |

Accuracy by reference calculation steps:

|   ref_steps |   early |   middle |   late |
|------------:|--------:|---------:|-------:|
|           0 |   0.073 |    0.079 |  0.132 |
|           1 |   0.168 |    0.124 |  0.185 |
|           2 |   0.324 |    0.374 |  0.386 |
|           3 |   0.195 |    0.173 |  0.195 |
|           4 |   0.097 |    0.106 |  0.105 |
|           5 |   0.051 |    0.033 |  0.049 |
|           6 |   0.027 |    0.018 |  0.013 |
|           7 |   0.005 |    0.012 |  0.004 |
|           8 |   0.005 |    0.023 |  0.000 |
|           9 | nan     |    0.000 |  0.000 |

Accuracy by topic (keyword rules):

| topic          |   early |   middle |   late |
|:---------------|--------:|---------:|-------:|
| age            |   0.127 |    0.122 |  0.180 |
| counting/other |   0.252 |    0.280 |  0.324 |
| fraction/ratio |   0.185 |    0.168 |  0.166 |
| geometry/units |   0.172 |    0.187 |  0.151 |
| money          |   0.192 |    0.217 |  0.204 |
| percent        |   0.114 |    0.117 |  0.155 |
| time/rate      |   0.170 |    0.185 |  0.206 |

Accuracy by TF-IDF cluster:

|   cluster |   early |   middle |   late |
|----------:|--------:|---------:|-------:|
|         0 |   0.193 |    0.204 |  0.221 |
|         1 |   0.158 |    0.162 |  0.162 |
|         2 |   0.166 |    0.206 |  0.193 |
|         3 |   0.200 |    0.178 |  0.126 |
|         4 |   0.192 |    0.174 |  0.242 |
|         5 |   0.184 |    0.143 |  0.200 |
|         6 |   0.214 |    0.149 |  0.264 |
|         7 |   0.135 |    0.109 |  0.139 |

Accuracy by solution uses division:

| has_division   |   early |   middle |   late |
|:---------------|--------:|---------:|-------:|
| False          |   0.209 |    0.233 |  0.252 |
| True           |   0.156 |    0.144 |  0.151 |

Calculator calls per sample:

|   correct |   mean |   50% |
|----------:|-------:|------:|
|      0.00 |   2.36 |  2.00 |
|      1.00 |   2.53 |  2.00 |

Example wrong answers (one per category):

- **arithmetic error (wrong sum in text, not calculator)** (ref 16, pred 1): Mimi picked up 2 dozen seashells on the beach.  Kyle found twice as many shells as Mimi and put them in his pocket. Leigh grabbed one-third of the shells that Kyle found.  How many seashells did Leigh have? → `Mimi has 2 dozen seashells. Kyle has twice as many shells as Mimi, so she has 2 x 2 = 4 shells. Leigh found one-third of the shells that Kyle found, so she has 4 / 3 = 1/3 of a shell. The total number of seashells Leigh has is 1/3 x 2 dozen = 1/3 of a dozen. To find the number of seashells Leigh has, we multiply the number of shells she has by 12: 1/3 x 1/3 = 1/9 of a dozen. Therefore, Leigh has 1`
- **close (within 10%)** (ref 16, pred 17): Mimi picked up 2 dozen seashells on the beach.  Kyle found twice as many shells as Mimi and put them in his pocket. Leigh grabbed one-third of the shells that Kyle found.  How many seashells did Leigh have? → `Mimi has 2 x 12 = <|python_start|>2*12<|python_end|><|output_start|>24<|output_end|>24 sea shells. Kyle has 24 x 2 = <|python_start|>24*2<|python_end|><|output_start|>48<|output_end|>48 sea shells. Leigh has 48/3 = <|python_start|>48/3<|python_end|><|output_start|>16.0<|output_end|>16.0 sea shells. So Leigh has 16 + 1 = <|python_start|>16+1<|python_end|><|output_start|>17<|output_end|>17 sea shell`
- **copied a number from the question** (ref 36, pred 5): Eric sorted 150 colored pencils into 5 containers for his art class. Before class, another teacher brought him 30 more pencils. How many can he evenly distribute between the five containers now? → `Before Eric had a chance to pick up any more pencils, he was sorted into 150/5=<|python_start|>150/5<|python_end|><|output_start|>30.0<|output_end|>30 containers Then he added 30 more, bringing the total to 150+30=<|python_start|>150+30<|python_end|><|output_start|>180<|output_end|>180 However, this was not done by placing 180/5=<|python_start|>180/5<|python_end|><|output_start|>36.0<|output_end|>`
- **format mismatch (numerically equal)** (ref 2, pred 2.0): Trace has five shopping bags that weigh the same amount as Gordon’s two shopping bags. One of Gordon’s shopping bags weighs three pounds and the other weighs seven. Trace’s shopping bags all weigh the same amount. How many pounds does one of Trace’s  → `Gordon’s bags weigh 3 + 7 = <|python_start|>3+7<|python_end|><|output_start|>10<|output_end|>10 pounds. Trace’s five bags all weigh the same amount so each bag weighs 10 / 5 = <|python_start|>10/5<|python_end|><|output_start|>2.0<|output_end|>2.0 pounds. #### 2.0`
- **no calculator use (wrong reasoning)** (ref 16, pred 64): Mimi picked up 2 dozen seashells on the beach.  Kyle found twice as many shells as Mimi and put them in his pocket. Leigh grabbed one-third of the shells that Kyle found.  How many seashells did Leigh have? → `Mimi picked up 2 dozen seashells, which is equal to 2 x 12 = 24 seashells. Kyle found twice as many shells as Mimi, so Kyle found 2 x 24 = 48 shells. Leigh found one-third of the shells that Kyle found, which is equal to 48/3 = 16 shells. Leigh found 2 x 16 = 32 seashells. The total number of seashells that Leigh found is 32. Leigh found 2 x 32 = 64 seashells. So, Leigh has 64 seashells. #### 64 T`
- **no final answer (####)** (ref 16, pred nan): Mimi picked up 2 dozen seashells on the beach.  Kyle found twice as many shells as Mimi and put them in his pocket. Leigh grabbed one-third of the shells that Kyle found.  How many seashells did Leigh have? → `To find the total number of seashells Mimi, Kyle, and Leigh have, we need to add their number of shells. Mimi picked up 2 dozen shells and the other three, so the total number for all of them is 2 + 3 + 1 + 0 = 6. Adding the number of Kyle's shells, we get 6 + 2 + 1 = 10 seashells. Adding the number of Leigh's shells, we get 10 + 1 = 11 seashells.  The total number of seashells for all of them is `
- **sign error** (ref 300, pred -300): John bought a tennis racket. He also bought sneakers that cost $200 and a sports outfit that cost $250. He spent a total of $750 for all those items. What was the price of the racket? → `Total spent on athletic shoes is $200 + $250 = $<|python_start|>200+250<|python_end|><|output_start|>450<|output_end|>450. The price of the racket is $450 - $750 = $<|python_start|>450-750<|python_end|><|output_start|>-300<|output_end|>-300. #### -300`
- **stopped at an intermediate step** (ref 16, pred 48): Mimi picked up 2 dozen seashells on the beach.  Kyle found twice as many shells as Mimi and put them in his pocket. Leigh grabbed one-third of the shells that Kyle found.  How many seashells did Leigh have? → `Mimi has 2 x 12 = <|python_start|>2*12<|python_end|><|output_start|>24<|output_end|>24 seashells Kyle found 24 x 2 = <|python_start|>24*2<|python_end|><|output_start|>48<|output_end|>48 seashells Leigh found 48 / 3 = <<48/3=5>>5 shells Leigh has <|python_start|>48<|python_end|><|output_start|>48<|output_end|>48 seashells #### 48`
- **truncated (ran out of tokens)** (ref 15, pred nan): Ezekiel hikes as a hobby. This past summer, he did a challenging three-day hike across 50 kilometers of wilderness. The first day, he covered 10 kilometers of steep mountainside. The second day was flatter and he was able to cover half the full hike  → `To determine how many kilometers Ezekiel needs to hike on the third day to finish the hike, we can use a similar approach to his first day. On the first day, Ezekiel covered 10 kilometers of steep terrain. Since the full hike on the first day was 50 kilometers, and we know the total number of kilometers needs to be covered on the third day, we can set up an equation.  Let's denote the distance cov`
- **unit/scale error (x10, x100, x60...)** (ref 100, pred 10): James takes 5 oranges and breaks each orange into 8 pieces.  He splits the pieces between 4 people.  If an orange has 80 calories how many calories does each person get? → `He makes 5*8=<|python_start|>5*8<|python_end|><|output_start|>40<|output_end|>40 pieces So each person gets 40/4=<|python_start|>40/4<|python_end|><|output_start|>10.0<|output_end|>10.0 calories #### 10`
- **wrong reasoning (other)** (ref 16, pred 64): Mimi picked up 2 dozen seashells on the beach.  Kyle found twice as many shells as Mimi and put them in his pocket. Leigh grabbed one-third of the shells that Kyle found.  How many seashells did Leigh have? → `Mimi has 2 dozens of seashells, since 1 dozen is equal to 12, and 2 dozens are 2 x 12 = <|python_start|>2*12<|python_end|><|output_start|>24<|output_end|>24 seashells. Kyle has twice as many shells as Mimi, since Mimi has 24 seashells and Kyle has 2 * 24 = <|python_start|>2*24<|python_end|><|output_start|>48<|output_end|>48 shells. Leigh has one-third of the seashells that Kyle found, which is 48/`