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

## format

Problem outcomes over all rollouts:

| outcome                     |   count |
|:----------------------------|--------:|
| never (0/16)                |    3442 |
| at most half (1-8 of 16)    |    2674 |
| more than half (9-15 of 16) |    1110 |
| always (16/16)              |     246 |

Group outcomes by phase (16 samples of one problem; all-wrong and all-right groups give no gradient):

| phase   |   all wrong |   mixed |   all right |
|:--------|------------:|--------:|------------:|
| early   |       0.444 |   0.542 |       0.014 |
| late    |       0.460 |   0.492 |       0.048 |

Answer format vs non-integer calculator results (rollouts):

| phase   |   P(#### | all calculator results integer) |   P(#### | some result non-integer) |   share with a non-integer result |   accuracy | non-integer result |
|:--------|-------------------------------------------:|------------------------------------:|----------------------------------:|--------------------------------:|
| early   |                                      0.850 |                               0.937 |                             0.135 |                           0.055 |
| middle  |                                      0.863 |                               0.919 |                             0.126 |                           0.057 |
| late    |                                      0.846 |                               0.838 |                             0.127 |                           0.053 |

Eval set (400 problems x 8 samples, temp 1.0): format vs correctness by step.
pass@1 = P(####) x P(correct | ####).

|   step |   pass@1 (temp 1) |   P(####) |   P(correct | ####) |   mean tokens |   stopped at a sentence end, no #### |   stopped inside a calculator call |   stopped mid-sentence |   stopped right after a calculator result |   truncated (256 tokens) |
|-------:|------------------:|----------:|--------------------:|--------------:|-------------------------------------:|-----------------------------------:|-----------------------:|------------------------------------------:|-------------------------:|
|      0 |             0.020 |     0.409 |               0.050 |       182.773 |                                0.377 |                              0.000 |                  0.005 |                                     0.000 |                    0.209 |
|     60 |             0.117 |     0.880 |               0.132 |        80.670 |                                0.002 |                              0.004 |                  0.108 |                                     0.003 |                    0.003 |
|    120 |             0.130 |     0.936 |               0.139 |        86.985 |                                0.002 |                              0.004 |                  0.056 |                                     0.001 |                    0.002 |
|    180 |             0.131 |     0.848 |               0.154 |        80.607 |                                0.005 |                              0.007 |                  0.131 |                                     0.005 |                    0.004 |
|    240 |             0.143 |     0.900 |               0.159 |        79.349 |                                0.004 |                              0.006 |                  0.088 |                                     0.002 |                    0.001 |
|    300 |             0.142 |     0.859 |               0.165 |        78.449 |                                0.003 |                              0.007 |                  0.125 |                                     0.003 |                    0.002 |
|    360 |             0.154 |     0.847 |               0.182 |        83.976 |                                0.004 |                              0.005 |                  0.140 |                                     0.004 |                    0.000 |
|    420 |             0.169 |     0.844 |               0.200 |        82.486 |                                0.007 |                              0.006 |                  0.129 |                                     0.013 |                    0.000 |

Eval problems by solve rate, step 0 -> step 420 (pass@8: 0.113 -> 0.357):

| step 0   |   0/8 |   <50% |   >=50% |   8/8 |
|:---------|------:|-------:|--------:|------:|
| 0/8      |   249 |     66 |      28 |    12 |
| <50%     |     8 |     16 |      10 |     9 |
| >=50%    |     0 |      1 |       0 |     1 |
| 8/8      |     0 |      0 |       0 |     0 |

Counterfactual: the baseline's rollouts re-scored with each reward in gsm8k_rewards.REWARDS

|          |   groups with zero signal |   all-wrong groups that get signal |   mean |advantage| |   mean reward of wrong samples |
|:---------|--------------------------:|-----------------------------------:|-------------------:|-------------------------------:|
| correct  |                     0.494 |                              0.000 |              0.150 |                          0.000 |
| format   |                     0.172 |                              0.698 |              0.162 |                          0.082 |
| process  |                     0.114 |                              0.824 |              0.180 |                          0.056 |
| combined |                     0.058 |                              0.945 |              0.189 |                          0.138 |

Error categories:

| error                                                  |   share of wrong samples |
|:-------------------------------------------------------|-------------------------:|
| wrong setup (right arithmetic on the wrong expression) |                    0.480 |
| no #### (stopped mid-sentence)                         |                    0.151 |
| stopped at an intermediate step                        |                    0.102 |
| wrong reasoning (other)                                |                    0.092 |
| arithmetic error (wrong sum in text, not calculator)   |                    0.055 |
| copied a number from the question                      |                    0.043 |
| close (within 10%)                                     |                    0.026 |
| no #### (stopped at a calculator call/result)          |                    0.019 |
| unit/scale error (x10, x100, x60...)                   |                    0.017 |
| no #### (finished text without an answer line)         |                    0.007 |
| no calculator use (wrong reasoning)                    |                    0.004 |
| truncated (ran out of tokens)                          |                    0.004 |
| sign error                                             |                    0.000 |
| format mismatch (numerically equal)                    |                    0.000 |

Error categories by phase:

| phase   |   arithmetic error (wrong sum in text, not calculator) |   close (within 10%) |   copied a number from the question |   format mismatch (numerically equal) |   no #### (finished text without an answer line) |   no #### (stopped at a calculator call/result) |   no #### (stopped mid-sentence) |   no calculator use (wrong reasoning) |   sign error |   stopped at an intermediate step |   truncated (ran out of tokens) |   unit/scale error (x10, x100, x60...) |   wrong reasoning (other) |   wrong setup (right arithmetic on the wrong expression) |
|:--------|-------------------------------------------------------:|---------------------:|------------------------------------:|--------------------------------------:|-------------------------------------------------:|------------------------------------------------:|---------------------------------:|--------------------------------------:|-------------:|----------------------------------:|--------------------------------:|---------------------------------------:|--------------------------:|---------------------------------------------------------:|
| early   |                                                  0.047 |                0.026 |                               0.043 |                                 0.000 |                                            0.014 |                                           0.024 |                            0.126 |                                 0.006 |        0.001 |                             0.101 |                           0.009 |                                  0.016 |                     0.094 |                                                    0.493 |
| middle  |                                                  0.058 |                0.030 |                               0.041 |                                 0.000 |                                            0.003 |                                           0.014 |                            0.149 |                                 0.002 |        0.000 |                             0.105 |                           0.001 |                                  0.018 |                     0.098 |                                                    0.482 |
| late    |                                                  0.062 |                0.022 |                               0.045 |                                 0.000 |                                            0.004 |                                           0.019 |                            0.181 |                                 0.003 |        0.000 |                             0.101 |                           0.000 |                                  0.016 |                     0.084 |                                                    0.462 |

Accuracy by reference calculation steps:

|   ref_steps |   early |   middle |   late |
|------------:|--------:|---------:|-------:|
|           0 |   0.149 |    0.096 |  0.155 |
|           1 |   0.164 |    0.132 |  0.200 |
|           2 |   0.332 |    0.421 |  0.427 |
|           3 |   0.199 |    0.196 |  0.232 |
|           4 |   0.107 |    0.130 |  0.131 |
|           5 |   0.054 |    0.047 |  0.070 |
|           6 |   0.020 |    0.023 |  0.027 |
|           7 |   0.022 |    0.026 |  0.015 |
|           8 |   0.010 |    0.010 |  0.000 |
|           9 | nan     |    0.000 |  0.062 |

Accuracy by topic (keyword rules):

| topic          |   early |   middle |   late |
|:---------------|--------:|---------:|-------:|
| age            |   0.148 |    0.184 |  0.158 |
| counting/other |   0.247 |    0.306 |  0.367 |
| fraction/ratio |   0.175 |    0.185 |  0.190 |
| geometry/units |   0.199 |    0.200 |  0.187 |
| money          |   0.234 |    0.273 |  0.248 |
| percent        |   0.135 |    0.160 |  0.165 |
| time/rate      |   0.171 |    0.199 |  0.244 |

Accuracy by TF-IDF cluster:

|   cluster |   early |   middle |   late |
|----------:|--------:|---------:|-------:|
|         0 |   0.174 |    0.161 |  0.207 |
|         1 |   0.187 |    0.202 |  0.276 |
|         2 |   0.191 |    0.215 |  0.249 |
|         3 |   0.189 |    0.263 |  0.235 |
|         4 |   0.216 |    0.229 |  0.234 |
|         5 |   0.191 |    0.200 |  0.189 |
|         6 |   0.187 |    0.261 |  0.262 |
|         7 |   0.149 |    0.148 |  0.138 |

Accuracy by solution uses division:

| has_division   |   early |   middle |   late |
|:---------------|--------:|---------:|-------:|
| False          |   0.218 |    0.265 |  0.282 |
| True           |   0.159 |    0.167 |  0.184 |

Calculator calls per sample:

|   correct |   mean |   50% |
|----------:|-------:|------:|
|      0.00 |   2.59 |  3.00 |
|      1.00 |   2.58 |  2.00 |

Example wrong answers (one per category):

- **arithmetic error (wrong sum in text, not calculator)** (ref 20, pred 100): The length of a rectangle is four times its width. If the area is 100 m2. what is the length of the rectangle? → `The area of the rectangle is 4 * 100 m2 = <|python_start|>4*100<|python_end|><|output_start|>400<|output_end|>400 m2. The length of the rectangle is 400 m2 / 4 = <|python_start|>400/4<|python_end|><|output_start|>100.0<|output_end|>100.0 m. #### 100`
- **close (within 10%)** (ref 72, pred 66): Keegan is in school for 7.5 hours each day and he is taking 7 classes. He has history and chemistry classes for a combined total of 1.5 hours. How many minutes does Keegan spend in one of his other classes on average? → `He has 7 - 1.5 = <|python_start|>7-1.5<|python_end|><|output_start|>5.5<|output_end|>5.5 hours of other classes. So, he takes 5.5 / 5 = <|python_start|>5.5/5<|python_end|><|output_start|>1.1<|output_end|>1.1 hour per other class. Thus, he spends 1.1 x 60 = <|python_start|>1.1*60<|python_end|><|output_start|>66.0<|output_end|>66.0 minutes on average. #### 66`
- **copied a number from the question** (ref 20, pred 9): Sue borrowed 15 books and 6 movies. She returned 8 books. She then returned a third of the movies to the library and checked out 9 more books. How many movies and books does Sue now have? → `Sue has 15-8 = <|python_start|>15-8<|python_end|><|output_start|>7<|output_end|>7 books left. Sue returned 6/3 = <|python_start|>6/3<|python_end|><|output_start|>2.0<|output_end|>2.0 movies to the library. Sue has 7+2 = <|python_start|>7+2<|python_end|><|output_start|>9<|output_end|>9 books and movies combined. #### 9`
- **format mismatch (numerically equal)** (ref 3, pred 3.0): Niko has bought 9 pairs of socks that cost $2 each and plans to resell them. He wants to gain 25% profit from four of the pairs of socks and $0.2 profit each for the other 5 pairs of socks. How much will his total profit be? → `Niko will earn $2 x 25/100 = $<|python_start|>2*25/100<|python_end|><|output_start|>0.5<|output_end|>0.5 profit from each of the first four pairs of socks. So, his total profit will be $0.5 x 4 = $<|python_start|>0.5*4<|python_end|><|output_start|>2.0<|output_end|>2.0. His earnings for the four pairs of socks are $2 x 4 = $<|python_start|>2*4<|python_end|><|output_start|>8<|output_end|>8. His tota`
- **no #### (finished text without an answer line)** (ref 15, pred nan): Ezekiel hikes as a hobby. This past summer, he did a challenging three-day hike across 50 kilometers of wilderness. The first day, he covered 10 kilometers of steep mountainside. The second day was flatter and he was able to cover half the full hike  → `To find out how many kilometers Ezekiel had to hike on the third day, we need to subtract the distance of the first day from the distance of the second day's hike.  The first day Ezekiel did was 10 kilometers, and since the second day was half the distance, it was 5 kilometers.  So, the distance of the first day is 10 - 5 = 5 kilometers.  On the second day, he hiked 50 kilometers.  To find out how`
- **no #### (stopped at a calculator call/result)** (ref 21, pred nan): Tricia buys large bottles of iced coffee that have 6 servings per container.  She drinks half a container a day.  The coffee is currently on sale for $3.00 a bottle.  How much will it cost her to buy enough bottles to last for 2 weeks? → `She drinks half a container a day and there are 6 servings in 1 container so she drinks 6/6 = <|python_start|>6/`
- **no #### (stopped mid-sentence)** (ref 13, pred nan): Corna wants to buy a shirt. The store buys the shirt for $20, but charges 30% for profit. However, the shirt is on sale for 50% off the selling price. What is the price now? → `First find how much the store makes in profit: $20 * 0.30 = $<|python_start|>20*0.30<|python_end|><|output_start|>6.0<|output_end|>6.0. Then subtract the final price from the selling price from the buying price to find the price before the sale: $20`
- **no calculator use (wrong reasoning)** (ref 125, pred 30): Jackson has 5 times more money than Williams. Together, they have $150. How much money, in dollars, does Jackson have? → `Let x be the amount Williams has. Jackson has 5*x dollars. We know Williams has 5*x+x = 150. Simplifying the equation, we get 5*x = 150. Dividing both sides by 5, we get x=30. #### 30`
- **sign error** (ref 8, pred -8): Linda was gathering eggs from her chicken coops. When she was done, she had three times as many white eggs as brown eggs. On her way back to the house, she stumbled, dropping her egg basket. Upon inspecting the damage, she found that all 5 of the bro → `Linda had 5 x 3 = <|python_start|>5*3<|python_end|><|output_start|>15<|output_end|>15 white eggs. Linda had 12 - 5 = <|python_start|>12-5<|python_end|><|output_start|>7<|output_end|>7 brown eggs. So, she broke 7 - 15 = <|python_start|>7-15<|python_end|><|output_start|>-8<|output_end|>-8. #### -8`
- **stopped at an intermediate step** (ref 8, pred 3): A gallon of whole milk that normally costs $3 is now sold at $2. A box of cereal was sold at a discount of $1. How much will you save via discounts if you buy 3 gallons of whole milk and 5 boxes of cereal? → `The cereal will cost 3 x $2 = $<|python_start|>3*2<|python_end|><|output_start|>6<|output_end|>6. The discount for buying 3 gallons of whole milk is $6 - $3 = $<|python_start|>6-3<|python_end|><|output_start|>3<|output_end|>3. The discount for buying 5 boxes of cereal is $1 - $1 = $<|python_start|>1-1<|python_end|><|output_start|>0<|output_end|>0. You will save $3 - $6 = $<|python_start|>3-6<|pyth`
- **truncated (ran out of tokens)** (ref 7, pred nan): Toby is dining out with his friend. They each order a cheeseburger for $3.65. He gets a milkshake for $2 and his friend gets a coke for $1. They split a large fries that cost $4. His friend also gets three cookies that cost $.5 each. The tax is $.2.  → `The cost of the cheeseburger is 3.65 x 2 = <|python_start|>3.65*2<|python_end|><|output_start|>7.3<|output_end|>7.3. The cost of the cookies is 2 x .5 = <|python_start|>2*.5<|python_end|><|output_start|>1.0<|output_end|>1.0. The cost of the large fries is 4 x .2 = <|python_start|>4*.2<|python_end|><|output_start|>0.8<|output_end|>0.8. The cost of the cookies and the tax is 7.3 + 1 + 0.8 = <|python`
- **unit/scale error (x10, x100, x60...)** (ref 60, pred 6): Oprah has 3500 cars in her collection. If the average number of cars she gives away per year is 50, how many years will it take to reduce her car collection to 500? → `If Oprah gives away 50 cars per year, she will have 3500-50 = <|python_start|>3500-50<|python_end|><|output_start|>3450<|output_end|>3450 cars left. If she wants to reduce the number of cars she's left by 500, it will take her 3450/500 = <|python_start|>3450/500<|python_end|><|output_start|>6.9<|output_end|>6.9 years. #### 6`
- **wrong reasoning (other)** (ref 5, pred 28): A box of ice cream bars costs $7.50 and contains three bars.  6 friends want to each eat 2 bars.  How much money will that require per person? → `Each person eats 2 bars so 6 friends would eat 6*2 = <|python_start|>6*2<|python_end|><|output_start|>12<|output_end|>12 bars. The box contains 3 bars so 12 bars/box x 3 bars = $<|python_start|>12*3<|python_end|><|output_start|>36<|output_end|>36. So each person will cost $7.50 - $36 = $<|python_start|>7.5-36<|python_end|><|output_start|>-28.5<|output_end|>28.5 per person. #### 28`
- **wrong setup (right arithmetic on the wrong expression)** (ref 24, pred 90): Eight people fit in a row on an airplane, and there are 12 rows. Only 3/4 of the seats in each row are allowed to be seated. How many seats will not be occupied on that plane? → `There are 8 x 12 = <|python_start|>8*12<|python_end|><|output_start|>96<|output_end|>96 seats in 1 row. Only 8 x 3/4 = <|python_start|>8*3/4<|python_end|><|output_start|>6.0<|output_end|>6.0 seats in each row are allowed to be seated. So, there are 96 - 6 = <|python_start|>96-6<|python_end|><|output_start|>90<|output_end|>90 seats that are not allowed to be seated. #### 90`