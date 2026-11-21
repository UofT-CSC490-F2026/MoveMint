# Part 3 analysis

TF-IDF clusters (top terms):

- 0: minutes, long, takes, time, hours, spend (n=359)
- 1: books, pages, read, book, reads, library (n=181)
- 2: number, does, total, day, times, did (n=4395)
- 3: cost, money, costs, buy, bought, pay (n=1227)
- 4: apples, pounds, oranges, weight, pound, weighs (n=334)
- 5: hours, miles, hour, day, week, days (n=563)
- 6: students, class, school, girls, boys, student (n=206)
- 7: years, old, age, older, twice, ages (n=208)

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

## process

Problem outcomes over all rollouts:

| outcome                     |   count |
|:----------------------------|--------:|
| never (0/16)                |    3348 |
| at most half (1-8 of 16)    |    2805 |
| more than half (9-15 of 16) |    1124 |
| always (16/16)              |     195 |

Group outcomes by phase (16 samples of one problem; all-wrong and all-right groups give no gradient):

| phase   |   all wrong |   mixed |   all right |
|:--------|------------:|--------:|------------:|
| early   |       0.413 |   0.573 |       0.014 |
| late    |       0.477 |   0.487 |       0.036 |

Answer format vs non-integer calculator results (rollouts):

| phase   |   P(#### | all calculator results integer) |   P(#### | some result non-integer) |   share with a non-integer result |   accuracy | non-integer result |
|:--------|-------------------------------------------:|------------------------------------:|----------------------------------:|--------------------------------:|
| early   |                                      0.824 |                               0.922 |                             0.126 |                           0.050 |
| middle  |                                      0.809 |                               0.735 |                             0.125 |                           0.062 |
| late    |                                      0.781 |                               0.580 |                             0.117 |                           0.045 |

Eval set (400 problems x 8 samples, temp 1.0): format vs correctness by step.
pass@1 = P(####) x P(correct | ####).

|   step |   pass@1 (temp 1) |   P(####) |   P(correct | ####) |   mean tokens |   stopped at a sentence end, no #### |   stopped inside a calculator call |   stopped mid-sentence |   stopped right after a calculator result |   truncated (256 tokens) |
|-------:|------------------:|----------:|--------------------:|--------------:|-------------------------------------:|-----------------------------------:|-----------------------:|------------------------------------------:|-------------------------:|
|      0 |             0.020 |     0.409 |               0.050 |       182.773 |                                0.377 |                              0.000 |                  0.005 |                                     0.000 |                    0.209 |
|     60 |             0.120 |     0.877 |               0.137 |        91.001 |                                0.003 |                              0.009 |                  0.097 |                                     0.011 |                    0.003 |
|    120 |             0.119 |     0.841 |               0.142 |        86.864 |                                0.004 |                              0.007 |                  0.133 |                                     0.012 |                    0.003 |
|    180 |             0.133 |     0.808 |               0.165 |        83.101 |                                0.004 |                              0.005 |                  0.166 |                                     0.014 |                    0.002 |
|    240 |             0.146 |     0.810 |               0.181 |        80.532 |                                0.007 |                              0.006 |                  0.145 |                                     0.031 |                    0.002 |
|    300 |             0.158 |     0.755 |               0.210 |        81.620 |                                0.003 |                              0.008 |                  0.179 |                                     0.052 |                    0.002 |
|    360 |             0.146 |     0.716 |               0.204 |        77.032 |                                0.007 |                              0.015 |                  0.212 |                                     0.049 |                    0.002 |
|    420 |             0.157 |     0.748 |               0.210 |        82.183 |                                0.005 |                              0.011 |                  0.176 |                                     0.057 |                    0.002 |

Eval problems by solve rate, step 0 -> step 420 (pass@8: 0.113 -> 0.335):

| step 0   |   0/8 |   <50% |   >=50% |   8/8 |
|:---------|------:|-------:|--------:|------:|
| 0/8      |   256 |     62 |      29 |     8 |
| <50%     |    10 |     12 |      13 |     8 |
| >=50%    |     0 |      1 |       1 |     0 |
| 8/8      |     0 |      0 |       0 |     0 |

Counterfactual: the baseline's rollouts re-scored with each reward in gsm8k_rewards.REWARDS

|          |   groups with zero signal |   all-wrong groups that get signal |   mean |advantage| |   mean reward of wrong samples |
|:---------|--------------------------:|-----------------------------------:|-------------------:|-------------------------------:|
| correct  |                     0.474 |                              0.000 |              0.156 |                          0.000 |
| format   |                     0.104 |                              0.825 |              0.172 |                          0.074 |
| process  |                     0.103 |                              0.829 |              0.186 |                          0.057 |
| combined |                     0.039 |                              0.972 |              0.198 |                          0.131 |

Error categories:

| error                                                  |   share of wrong samples |
|:-------------------------------------------------------|-------------------------:|
| wrong setup (right arithmetic on the wrong expression) |                    0.436 |
| no #### (stopped mid-sentence)                         |                    0.188 |
| stopped at an intermediate step                        |                    0.104 |
| wrong reasoning (other)                                |                    0.076 |
| no #### (stopped at a calculator call/result)          |                    0.056 |
| arithmetic error (wrong sum in text, not calculator)   |                    0.042 |
| copied a number from the question                      |                    0.041 |
| close (within 10%)                                     |                    0.025 |
| unit/scale error (x10, x100, x60...)                   |                    0.014 |
| no #### (finished text without an answer line)         |                    0.010 |
| truncated (ran out of tokens)                          |                    0.005 |
| no calculator use (wrong reasoning)                    |                    0.004 |
| sign error                                             |                    0.000 |
| format mismatch (numerically equal)                    |                    0.000 |

Error categories by phase:

| phase   |   arithmetic error (wrong sum in text, not calculator) |   close (within 10%) |   copied a number from the question |   format mismatch (numerically equal) |   no #### (finished text without an answer line) |   no #### (stopped at a calculator call/result) |   no #### (stopped mid-sentence) |   no calculator use (wrong reasoning) |   sign error |   stopped at an intermediate step |   truncated (ran out of tokens) |   unit/scale error (x10, x100, x60...) |   wrong reasoning (other) |   wrong setup (right arithmetic on the wrong expression) |
|:--------|-------------------------------------------------------:|---------------------:|------------------------------------:|--------------------------------------:|-------------------------------------------------:|------------------------------------------------:|---------------------------------:|--------------------------------------:|-------------:|----------------------------------:|--------------------------------:|---------------------------------------:|--------------------------:|---------------------------------------------------------:|
| early   |                                                  0.046 |                0.024 |                               0.045 |                                 0.000 |                                            0.018 |                                           0.036 |                            0.140 |                                 0.006 |        0.000 |                             0.103 |                           0.011 |                                  0.015 |                     0.090 |                                                    0.466 |
| middle  |                                                  0.047 |                0.026 |                               0.041 |                                 0.000 |                                            0.004 |                                           0.052 |                            0.200 |                                 0.002 |        0.000 |                             0.103 |                           0.002 |                                  0.014 |                     0.075 |                                                    0.434 |
| late    |                                                  0.032 |                0.025 |                               0.037 |                                 0.000 |                                            0.007 |                                           0.081 |                            0.226 |                                 0.004 |        0.000 |                             0.105 |                           0.002 |                                  0.013 |                     0.062 |                                                    0.407 |

Accuracy by reference calculation steps:

|   ref_steps |   early |   middle |   late |
|------------:|--------:|---------:|-------:|
|           0 |   0.109 |    0.082 |  0.177 |
|           1 |   0.174 |    0.144 |  0.194 |
|           2 |   0.326 |    0.412 |  0.434 |
|           3 |   0.212 |    0.206 |  0.214 |
|           4 |   0.127 |    0.136 |  0.113 |
|           5 |   0.055 |    0.054 |  0.063 |
|           6 |   0.021 |    0.028 |  0.027 |
|           7 |   0.013 |    0.021 |  0.006 |
|           8 |   0.005 |    0.020 |  0.000 |
|           9 | nan     |    0.000 |  0.188 |

Accuracy by topic (keyword rules):

| topic          |   early |   middle |   late |
|:---------------|--------:|---------:|-------:|
| age            |   0.129 |    0.148 |  0.105 |
| counting/other |   0.258 |    0.319 |  0.365 |
| fraction/ratio |   0.183 |    0.195 |  0.183 |
| geometry/units |   0.190 |    0.233 |  0.203 |
| money          |   0.231 |    0.255 |  0.249 |
| percent        |   0.140 |    0.152 |  0.173 |
| time/rate      |   0.182 |    0.199 |  0.213 |

Accuracy by TF-IDF cluster:

|   cluster |   early |   middle |   late |
|----------:|--------:|---------:|-------:|
|         0 |   0.178 |    0.194 |  0.168 |
|         1 |   0.201 |    0.155 |  0.278 |
|         2 |   0.199 |    0.223 |  0.243 |
|         3 |   0.190 |    0.252 |  0.230 |
|         4 |   0.220 |    0.248 |  0.235 |
|         5 |   0.202 |    0.177 |  0.182 |
|         6 |   0.189 |    0.273 |  0.265 |
|         7 |   0.139 |    0.146 |  0.120 |

Accuracy by solution uses division:

| has_division   |   early |   middle |   late |
|:---------------|--------:|---------:|-------:|
| False          |   0.222 |    0.259 |  0.271 |
| True           |   0.167 |    0.179 |  0.182 |

Calculator calls per sample:

|   correct |   mean |   50% |
|----------:|-------:|------:|
|      0.00 |   2.49 |  2.00 |
|      1.00 |   2.58 |  2.00 |

Example wrong answers (one per category):

- **arithmetic error (wrong sum in text, not calculator)** (ref 120, pred 15): Every hour Joanne has to collect the coins out of the fountain inside the mall. During the first hour, she collected 15 coins. For the next two hours, she collected 35 coins from the fountain. In the fourth hour, she collected 50 coins from the fount → `15+35=<|python_start|>15+35<|python_end|><|output_start|>50<|output_end|>50 coins 50-15=<|python_start|>50-15<|python_end|><|output_start|>35<|output_end|>35 coins The fourth hour had 4*35=<|python_start|>4*35<|python_end|><|output_start|>140<|output_end|>140 coins. After giving some away, she had 35-50=<|python_start|>35-50<|python_end|><|output_start|>-15<|output_end|>15 coins. #### 15`
- **close (within 10%)** (ref 554, pred 600): June's mom promises to pay her 1 cent for every cloverleaf she picks from the lawn. June picks 200 clovers in total. 75% have 3 petals. 24% have two petals and 1% have four petals. How many cents does June earn? → `There are 150 clovers with 3 leaves because 200 times .75 equals <|python_start|>200*.75<|python_end|><|output_start|>150.0<|output_end|>150.0. There are 48 clovers with 2 leaves because 200 times .24 equals <|python_start|>200*.24<|python_end|><|output_start|>48.0<|output_end|>48.0. There are 2 clovers with four leaves because 200 times .01 equals <|python_start|>200*.01<|python_end|><|output_sta`
- **copied a number from the question** (ref 80, pred 60): In a triangle with angles A, B, and C, A is 60 degrees, and B is two times as big as C. Calculate the angle of B. → `If A is 60 degrees, then B is two times A = 2A = 2*60 =<|python_start|>2*60<|python_end|><|output_start|>120<|output_end|>120 degrees. In a triangle, the sum of the angles is 180 degrees, so angle B is 180-120 =<|python_start|>180-120<|python_end|><|output_start|>60<|output_end|>60 degrees. #### 60`
- **format mismatch (numerically equal)** (ref 125, pred 0125): For every 100 additional people that board a spaceship, its speed is halved. If the speed of the spaceship with 200 people on board is 500km per hour, what is its speed in km/hr when there are 400 people on board? → `For 200 people the ship speed is 500 km/hr / 100 people = <|python_start|>500/100<|python_end|><|output_start|>5.0<|output_end|>5.0 km/hr With 400 people the ship speed is 5.0 km/hr / 400 people = <|python_start|>5.0/400<|python_end|><|output_start|>0.0125<|output_end|>0.0125 km/hr #### 0125`
- **no #### (finished text without an answer line)** (ref 25, pred nan): A jar contains 9 blue pens, 21 black pens, and 6 red pens. Four blue pens are removed and then seven black pens are removed. How many pens are left in the jar? → `To find the total number of pens left in the jar, let's start by understanding the initial problem. We know that the jar contains 9 blue pens, 21 black pens, and 6 red pens. We've also been given that four of the 9 blue pens were removed, leaving 29 pens in the jar to be filled with pens.  At this point, we are faced with a situation where we must subtract the number of pens that were removed from`
- **no #### (stopped at a calculator call/result)** (ref 8, pred nan): Maria is chopping up vegetables for a stew. She wants to cut up six times as many carrots as potatoes, twice as many onions as carrots, and 1/3 as many green beans as onions. If she has two potatoes, how many green beans does she need to cut? → `First, find the number of onions Maria needs: 6 * 2 = <|python_start|>6*2<|python_end|><|output_start|>12<|output_end|>12 onions. Then find the number of carrots Maria needs: 6 * 3 = <|python_start|>6*3<|python_end|><|output_start|>18<|output_end|>18 carrots. Then find the number of green beans Maria needs: 2 potatoes * 1/3 = <|python_start|>2*1/3<|python_end|><|output_start|>0.6666666666666666<|o`
- **no #### (stopped mid-sentence)** (ref 4, pred nan): The Indigo Restaurant receives 18 online customer reviews. They receive six 5-star reviews, seven 4-star reviews, four 3-star reviews, and one 2-star review. What is the average star rating for Indigo Restaurant based on these reviews? → `Total stars for 6 5 star reviews is 6 x 5 = <|python_start|>6*5<|python_end|><|output_start|>30<|output_end|>30 stars. Total stars for 7 4 star reviews is 7 x `
- **no calculator use (wrong reasoning)** (ref 8, pred 2): Delta, Beta and Gamma decided to share 40 donuts. Delta took 8 donuts and Beta took three times as many as Gamma. How many donuts did Gamma receive? → `Let x be the number of donuts that Gamma has. The total number of donuts that Delta and Beta have is 8 + 3x = 8 + 3x. Combining like terms, we get 4x = 8. Dividing both sides by 4, we get x = 8 / 4 = 2. Therefore, Gamma has x = 2 donuts. #### 2 The answer is: 2`
- **sign error** (ref 15, pred -15): Grover bought 3 boxes of face masks. He plans to sell them for $0.50 each. If each box has 20 face masks, and he bought the 3 boxes for $15, how much will be his total profit? → `Grover bought 3 boxes for $15, so he spent $15 x 3 = $<|python_start|>15*3<|python_end|><|output_start|>45<|output_end|>45 on the face masks. He bought each box for $20, so he spent $20 x 3 = $<|python_start|>20*3<|python_end|><|output_start|>60<|output_end|>60 on the face masks. Thus, his total profit is $45 - $60 = $<|python_start|>45-60<|python_end|><|output_start|>-15<|output_end|>-15. #### -1`
- **stopped at an intermediate step** (ref 26, pred 6): A liter of chlorine costs $10 and is now sold at 20% off. A box of soap that costs $16 is now sold at 25% off. How much will you save if you buy 3 liters of chlorine and 5 boxes of soap? → `For 3 liters of chlorine, I can save $10 x 20/100 = $<|python_start|>10*20/100<|python_end|><|output_start|>2.0<|output_end|>2.0. For 5 boxes of soap, I can save $16 x 25/100 = $<|python_start|>16*25/100<|python_end|><|output_start|>4.0<|output_end|>4.0. So the cost savings of me buying 3 liters of chlorine and 5 boxes of soap is $2.0 + $4.0 = $<|python_start|>2+4<|python_end|><|output_start|>6<|o`
- **truncated (ran out of tokens)** (ref 140, pred nan): Mr. Langsley commutes to work every day by bus. The bus picks him up at 6:00 a.m. and takes forty minutes to arrive at the first station. If Mr. Langsley arrives at work at 9:00 a.m., what's the total time taken in minutes from the first station to M → `Let's break down the problem by analyzing the given information and relationships between the time it takes to arrive at each station and the time taken to reach Mr. Langsley's workplace.  We know that the bus picks Mr. Langsley up at 6:00 a.m., taking a total of 40 minutes to arrive at the first station. This implies that it takes 40 minutes for the bus to reach Mr. Langsley's workplace.  After a`
- **unit/scale error (x10, x100, x60...)** (ref 34, pred 2040): Dustin and Sam are both reading. Dustin can read 75 pages in an hour. Sam can read 24 pages in an hour. How many more pages does Dustin read in 40 minutes compared to Sam? → `Dustin reads a total of 75 pages/hour x 40 minutes = <|python_start|>75*40<|python_end|><|output_start|>3000<|output_end|>3000 pages. Sam reads a total of 24 pages/hour x 40 minutes = <|python_start|>24*40<|python_end|><|output_start|>960<|output_end|>960 pages. Dustin reads 3000 - 960 = <|python_start|>3000-960<|python_end|><|output_start|>2040<|output_end|>2040 pages more. #### 2040`
- **wrong reasoning (other)** (ref 4000, pred 2000): The cash price of a refrigerator was $8000. Samantha wanted to buy the refrigerator but pay in installments. If she paid a deposit of $3000 and paid 30 equal monthly installments of $300 each, calculate how much money she would have saved by paying c → `The total monthly installments of $300 would be 300*12=<|python_start|>300*12<|python_end|><|output_start|>3600<|output_end|>3600 installments If she paid a deposit of $3000, she would have paid a total of $3000+$3000= $<|python_start|>3000+3000<|python_end|><|output_start|>6000<|output_end|>6000 for the entire purchase after paying the deposit. When she paid $8000 for the refrigerator, she would `
- **wrong setup (right arithmetic on the wrong expression)** (ref 108, pred 18): Shelly makes braided keychains for her friends at school. Each keychain takes 12 inches of thread to braid. This year, she made six friends in classes and half that number from after-school clubs. She wants to make each of them a keychain. How many i → `Shelly made 6 friends in 6 classes, so she made a total of 6 friends * 6 classes = <|python_start|>6*6<|python_end|><|output_start|>36<|output_end|>36 inches of thread. She also made half the number of friends from after-school clubs, which means she made 36 / 2 = <|python_start|>36/2<|python_end|><|output_start|>18.0<|output_end|>18.0 inches of thread. #### 18`