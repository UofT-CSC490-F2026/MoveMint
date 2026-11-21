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

## combined

Problem outcomes over all rollouts:

| outcome                     |   count |
|:----------------------------|--------:|
| never (0/16)                |    3368 |
| at most half (1-8 of 16)    |    2769 |
| more than half (9-15 of 16) |    1078 |
| always (16/16)              |     257 |

Group outcomes by phase (16 samples of one problem; all-wrong and all-right groups give no gradient):

| phase   |   all wrong |   mixed |   all right |
|:--------|------------:|--------:|------------:|
| early   |       0.425 |   0.557 |       0.018 |
| late    |       0.450 |   0.500 |       0.050 |

Answer format vs non-integer calculator results (rollouts):

| phase   |   P(#### | all calculator results integer) |   P(#### | some result non-integer) |   share with a non-integer result |   accuracy | non-integer result |
|:--------|-------------------------------------------:|------------------------------------:|----------------------------------:|--------------------------------:|
| early   |                                      0.865 |                               0.904 |                             0.136 |                           0.050 |
| middle  |                                      0.838 |                               0.823 |                             0.110 |                           0.044 |
| late    |                                      0.842 |                               0.691 |                             0.130 |                           0.040 |

Eval set (400 problems x 8 samples, temp 1.0): format vs correctness by step.
pass@1 = P(####) x P(correct | ####).

|   step |   pass@1 (temp 1) |   P(####) |   P(correct | ####) |   mean tokens |   stopped at a sentence end, no #### |   stopped inside a calculator call |   stopped mid-sentence |   stopped right after a calculator result |   truncated (256 tokens) |
|-------:|------------------:|----------:|--------------------:|--------------:|-------------------------------------:|-----------------------------------:|-----------------------:|------------------------------------------:|-------------------------:|
|      0 |             0.018 |     0.418 |               0.043 |       182.414 |                                0.368 |                              0.000 |                  0.006 |                                     0.000 |                    0.208 |
|     60 |             0.105 |     0.797 |               0.132 |        78.400 |                                0.002 |                              0.005 |                  0.172 |                                     0.021 |                    0.003 |
|    120 |             0.122 |     0.886 |               0.138 |        80.674 |                                0.004 |                              0.007 |                  0.094 |                                     0.009 |                    0.000 |
|    180 |             0.125 |     0.788 |               0.159 |        73.855 |                                0.004 |                              0.036 |                  0.143 |                                     0.028 |                    0.001 |
|    240 |             0.155 |     0.844 |               0.184 |        79.129 |                                0.003 |                              0.015 |                  0.120 |                                     0.018 |                    0.000 |
|    300 |             0.154 |     0.828 |               0.186 |        74.899 |                                0.003 |                              0.009 |                  0.118 |                                     0.040 |                    0.001 |
|    360 |             0.171 |     0.879 |               0.194 |        84.353 |                                0.002 |                              0.007 |                  0.072 |                                     0.038 |                    0.001 |
|    420 |             0.164 |     0.816 |               0.201 |        79.321 |                                0.003 |                              0.009 |                  0.108 |                                     0.063 |                    0.001 |

Eval problems by solve rate, step 0 -> step 420 (pass@8: 0.102 -> 0.347):

| step 0   |   0/8 |   <50% |   >=50% |   8/8 |
|:---------|------:|-------:|--------:|------:|
| 0/8      |   249 |     65 |      35 |    10 |
| <50%     |    12 |      7 |      13 |     7 |
| >=50%    |     0 |      1 |       1 |     0 |
| 8/8      |     0 |      0 |       0 |     0 |

Counterfactual: the baseline's rollouts re-scored with each reward in gsm8k_rewards.REWARDS

|          |   groups with zero signal |   all-wrong groups that get signal |   mean |advantage| |   mean reward of wrong samples |
|:---------|--------------------------:|-----------------------------------:|-------------------:|-------------------------------:|
| correct  |                     0.485 |                              0.000 |              0.150 |                          0.000 |
| format   |                     0.155 |                              0.733 |              0.164 |                          0.080 |
| process  |                     0.117 |                              0.817 |              0.180 |                          0.057 |
| combined |                     0.056 |                              0.953 |              0.190 |                          0.136 |

Error categories:

| error                                                  |   share of wrong samples |
|:-------------------------------------------------------|-------------------------:|
| wrong setup (right arithmetic on the wrong expression) |                    0.464 |
| no #### (stopped mid-sentence)                         |                    0.137 |
| stopped at an intermediate step                        |                    0.107 |
| arithmetic error (wrong sum in text, not calculator)   |                    0.076 |
| wrong reasoning (other)                                |                    0.064 |
| no #### (stopped at a calculator call/result)          |                    0.054 |
| copied a number from the question                      |                    0.045 |
| close (within 10%)                                     |                    0.027 |
| unit/scale error (x10, x100, x60...)                   |                    0.015 |
| no #### (finished text without an answer line)         |                    0.006 |
| truncated (ran out of tokens)                          |                    0.004 |
| no calculator use (wrong reasoning)                    |                    0.002 |
| sign error                                             |                    0.001 |
| format mismatch (numerically equal)                    |                    0.000 |

Error categories by phase:

| phase   |   arithmetic error (wrong sum in text, not calculator) |   close (within 10%) |   copied a number from the question |   format mismatch (numerically equal) |   no #### (finished text without an answer line) |   no #### (stopped at a calculator call/result) |   no #### (stopped mid-sentence) |   no calculator use (wrong reasoning) |   sign error |   stopped at an intermediate step |   truncated (ran out of tokens) |   unit/scale error (x10, x100, x60...) |   wrong reasoning (other) |   wrong setup (right arithmetic on the wrong expression) |
|:--------|-------------------------------------------------------:|---------------------:|------------------------------------:|--------------------------------------:|-------------------------------------------------:|------------------------------------------------:|---------------------------------:|--------------------------------------:|-------------:|----------------------------------:|--------------------------------:|---------------------------------------:|--------------------------:|---------------------------------------------------------:|
| early   |                                                  0.067 |                0.028 |                               0.049 |                                 0.000 |                                            0.014 |                                           0.023 |                            0.117 |                                 0.004 |        0.002 |                             0.104 |                           0.009 |                                  0.015 |                     0.078 |                                                    0.490 |
| middle  |                                                  0.084 |                0.025 |                               0.038 |                                 0.000 |                                            0.002 |                                           0.052 |                            0.154 |                                 0.001 |        0.000 |                             0.116 |                           0.000 |                                  0.016 |                     0.054 |                                                    0.456 |
| late    |                                                  0.078 |                0.027 |                               0.047 |                                 0.000 |                                            0.003 |                                           0.088 |                            0.139 |                                 0.002 |        0.000 |                             0.100 |                           0.001 |                                  0.013 |                     0.058 |                                                    0.444 |

Accuracy by reference calculation steps:

|   ref_steps |   early |   middle |   late |
|------------:|--------:|---------:|-------:|
|           0 |   0.106 |    0.084 |  0.113 |
|           1 |   0.159 |    0.135 |  0.196 |
|           2 |   0.329 |    0.400 |  0.425 |
|           3 |   0.222 |    0.201 |  0.232 |
|           4 |   0.114 |    0.126 |  0.118 |
|           5 |   0.050 |    0.045 |  0.066 |
|           6 |   0.027 |    0.023 |  0.033 |
|           7 |   0.016 |    0.015 |  0.015 |
|           8 |   0.021 |    0.007 |  0.007 |
|           9 | nan     |    0.000 |  0.125 |

Accuracy by topic (keyword rules):

| topic          |   early |   middle |   late |
|:---------------|--------:|---------:|-------:|
| age            |   0.105 |    0.165 |  0.163 |
| counting/other |   0.254 |    0.305 |  0.378 |
| fraction/ratio |   0.198 |    0.177 |  0.182 |
| geometry/units |   0.197 |    0.207 |  0.208 |
| money          |   0.208 |    0.251 |  0.231 |
| percent        |   0.135 |    0.163 |  0.176 |
| time/rate      |   0.181 |    0.194 |  0.224 |

Accuracy by TF-IDF cluster:

|   cluster |   early |   middle |   late |
|----------:|--------:|---------:|-------:|
|         0 |   0.170 |    0.148 |  0.189 |
|         1 |   0.203 |    0.198 |  0.247 |
|         2 |   0.207 |    0.215 |  0.248 |
|         3 |   0.175 |    0.237 |  0.231 |
|         4 |   0.209 |    0.250 |  0.231 |
|         5 |   0.189 |    0.180 |  0.178 |
|         6 |   0.199 |    0.279 |  0.265 |
|         7 |   0.138 |    0.108 |  0.141 |

Accuracy by solution uses division:

| has_division   |   early |   middle |   late |
|:---------------|--------:|---------:|-------:|
| False          |   0.215 |    0.254 |  0.272 |
| True           |   0.175 |    0.166 |  0.188 |

Calculator calls per sample:

|   correct |   mean |   50% |
|----------:|-------:|------:|
|      0.00 |   2.65 |  3.00 |
|      1.00 |   2.58 |  2.00 |

Example wrong answers (one per category):

- **arithmetic error (wrong sum in text, not calculator)** (ref 4, pred 5): Ittymangnark and Kingnook are an Eskimo couple living in the most northern region of the Alaskan wilderness.  Together, they live with their child, Oomyapeck.  Every day Ittymangnark catches enough fish for the three of them to eat for the day and th → `They are lucky to have split the fish into three equal parts, each getting two eyes, so they will get 22/3=<|python_start|>22/3<|python_end|><|output_start|>7.333333333333333<|output_end|>7 eyes Oomyapeck eats 2 eyes, so they will get 7-2=<|python_start|>7-2<|python_end|><|output_start|>5<|output_end|>5 eyes #### 5`
- **close (within 10%)** (ref 1670, pred 1810): Each year a store decreased the price of a certain model of TV by $35. If the price in 2001 was $1950, what was the price in 2009? → `Each year a store decreased the price of a certain model of TV by $35, so in 2001 the store decreased by $35 * 2 = $<|python_start|>35*2<|python_end|><|output_start|>70<|output_end|>70 The store had to pay $1950 in 2001 for a model that was worth $70 so the store had to pay $1950 - $70 = $<|python_start|>1950-70<|python_end|><|output_start|>1880<|output_end|>1880 In 2009 the store has to pay $1880`
- **copied a number from the question** (ref 15, pred 60): A bar of chocolate is made up of 60 pieces. If Michael takes half of the bar, Paige takes half of the remainder, and Mandy is left with what’s left of the chocolate bar, how many pieces of chocolate will Mandy get? → `Half of the bar is 60 / 2 = <|python_start|>60/2<|python_end|><|output_start|>30.0<|output_end|>30 pieces. The remainder of the bar is 30 + 60 = <|python_start|>30+60<|python_end|><|output_start|>90<|output_end|>90 pieces. Mandy is left with 90 - 30 = <|python_start|>90-30<|python_end|><|output_start|>60<|output_end|>60 pieces. #### 60`
- **format mismatch (numerically equal)** (ref 3, pred 3.0): Niko has bought 9 pairs of socks that cost $2 each and plans to resell them. He wants to gain 25% profit from four of the pairs of socks and $0.2 profit each for the other 5 pairs of socks. How much will his total profit be? → `Niko will earn $2 x 25/100 = $<|python_start|>2*25/100<|python_end|><|output_start|>0.5<|output_end|>0.5 profit from each of the first four pairs of socks. So, his total profit will be $0.5 x 4 = $<|python_start|>0.5*4<|python_end|><|output_start|>2.0<|output_end|>2.0. His earnings for the four pairs of socks are $2 x 4 = $<|python_start|>2*4<|python_end|><|output_start|>8<|output_end|>8. His tota`
- **no #### (finished text without an answer line)** (ref 8, pred nan): I run 12 miles in 90 minutes. What is my average speed in miles per hour? → `Your speed in miles per hour is 12 miles / 90 minutes = 0.5 miles per hour.`
- **no #### (stopped at a calculator call/result)** (ref 10, pred nan): John visits three different countries.  He stays in the first country for 2 weeks and he spends twice as long in each of the other two countries.  How much time does he spend on the trip? → `In the first two countries he spends 2*2 = <|python_start|>2*2<|python_end|><|output_start|>4<|output_end|>4 weeks. In all three countries he spends 2*3*In total = <|python_start|>2*3*In`
- **no #### (stopped mid-sentence)** (ref 4, pred nan): Carson is going to spend 4 hours at a carnival. The wait for the roller coaster is 30 minutes, the wait for the tilt-a-whirl is 60 minutes, and the wait for the giant slide is 15 minutes. If Carson rides the roller coaster 4 times and the tilt-a-whir → `The roller coaster takes 4*4=<|python_start|>4*4<|python_end|><|output_start|>16<|output_end|>16 minutes The tilt-a-whirl takes 60*1/`
- **no calculator use (wrong reasoning)** (ref 6, pred 4): Jordan's dog, Max, was born on the same day that Luka turned 4 years old.  Luka is exactly 2 years older than is Aubrey.  On Aubrey's 8th birthday, how many years old was Jordan's dog, Max? → `Since 8 years old is equal to the the 8th birthday of Luka (who was 4 years older than that on that day) then on Luka's 8th birthday, that was when Jordan's dog, Max was born So, Max was at the same age as Luka on the 8th birthday, which was 4 years old #### 4`
- **sign error** (ref 38, pred -38): Carter usually bakes 6 cheesecakes, 5 muffins, and 8 red velvet cakes regularly for a week. For this week he was able to bake triple the number of cheesecakes, muffins, chocolate moist cakes, and red velvet cakes. How much more cakes was Carter able  → `Carter can make 6 + 5 + 8 = <|python_start|>6+5+8<|python_end|><|output_start|>19<|output_end|>19 cakes regularly for a week. For this week, Carter can make 19 x 3 = <|python_start|>19*3<|python_end|><|output_start|>57<|output_end|>57 cakes. Carter was able to bake 57 - 6 = <|python_start|>57-6<|python_end|><|output_start|>51<|output_end|>51 cakes for this week. Carter was able to bake 51 - 5 = <|`
- **stopped at an intermediate step** (ref 6, pred 19): In a class of 25 students, students were asked if they like French fries, burgers, or neither. 15 students said they like French fries and 10 said they like burgers, with these statistics including the responses of 6 students who said they like both  → `15 + 10 = <|python_start|>15+10<|python_end|><|output_start|>25<|output_end|>25 students like French fries only. 6 students like both French fries and burgers, so 25 - 6 = <|python_start|>25-6<|python_end|><|output_start|>19<|output_end|>19 students do not like either food. #### 19`
- **truncated (ran out of tokens)** (ref 12, pred nan): Hank gave his wife, Delphine, a box of 24 chocolates for Valentine's Day.  On the first day, Delphine ate 4 chocolates.  On the second day, she ate 3 less than twice as many chocolates as she ate the first day.  On the third day, she ate two less tha → `On the second day, Delphine ate 4 - 3 = <|python_start|>4-3<|python_end|><|output_start|>1<|output_end|>1 chocolate. On the third day, she ate 1 - 2 = <|python_start|>1-2<|python_end|><|output_start|>-1<|output_end|>-1 chocolate. On the fourth day, she ate 2 - 1 - 1 = <|python_start|>2-1-1<|python_end|><|output_start|>0<|output_end|>0 chocolate. So on the fifth day, Delphine's number was 24 - 0 = `
- **unit/scale error (x10, x100, x60...)** (ref 600, pred 10): When it rains, the three holes in the garage roof leak water at different rates.  The largest hole leaks at a rate of 3 ounces of water  per minute.  The medium-sized hole leaks water at one-half the rate of the largest hole.  And the smallest hole l → `The three holes in the garage roof leak at 3 + 3/2 = 3.5 ounces per minute. The medium-sized hole leaks at 3 x 1/2 = <|python_start|>3.5*1/2<|python_end|><|output_start|>1.75<|output_end|>1.75 ounces per minute. The smallest hole leaks at 3 x 1/3 = <|python_start|>3*1/3<|python_end|><|output_start|>1.0<|output_end|>1 ounce per minute. In total, the three holes leak 3 + 1 + 1 = <|python_start|>3+1+`
- **wrong reasoning (other)** (ref 3, pred 3800000): A fast-food chain offers free delivery for a minimum purchase of $18. Danny ordered 2 quarter-pounder burgers for $3.20 each, 2 large fries that cost $1.90 each, and 2 milkshakes that cost $2.40 each. How much more worth of food should he order to av → `Two quarter-pounder burgers cost $3.20 x 2 = $<|python_start|>3.20*2<|python_end|><|output_start|>6.4<|output_end|>6.4. Two large fries cost $1.90 x 2 = $<|python_start|>2*1.9<|python_end|><|output_start|>3.8<|output_end|>3.8. Two milkshakes cost $2.40 x 2 = $<|python_start|>2*2.4<|python_end|><|output_start|>4.8<|output_end|>4.8. The total cost of the burgers, fries, and milkshakes is $6.4 + $3.8`
- **wrong setup (right arithmetic on the wrong expression)** (ref 1050, pred 450): Sandi had $600. She spent half of it at a farmer’s market. Gillian spent $150 more than three times Sandi's total. What is the total that Gillian spent at the farmer’s market? → `Sandi spent 600 / 2 = $<|python_start|>600/2<|python_end|><|output_start|>300.0<|output_end|>300 dollars at the farmer’s market. Gillian spent 300 + 150 = $<|python_start|>300+150<|python_end|><|output_start|>450<|output_end|>450 dollars at the farmer’s market. #### 450`