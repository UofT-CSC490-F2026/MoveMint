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

## ours

Problem outcomes over all rollouts:

| outcome        |   count |
|:---------------|--------:|
| never (0/16)   |    3657 |
| rarely (<50%)  |    2628 |
| mostly (>=50%) |    1010 |
| always (16/16) |     177 |

Group outcomes by phase (16 samples of one problem; all-wrong and all-right groups give no gradient):

| phase   |   all wrong |   mixed |   all right |
|:--------|------------:|--------:|------------:|
| early   |       0.450 |   0.532 |       0.018 |
| late    |       0.507 |   0.462 |       0.031 |

Answer format vs non-integer calculator results (rollouts):

| phase   |   P(#### | all calculator results integer) |   P(#### | some result non-integer) |   share with a non-integer result |   accuracy | non-integer result |
|:--------|-------------------------------------------:|------------------------------------:|----------------------------------:|--------------------------------:|
| early   |                                      0.817 |                               0.913 |                             0.121 |                           0.045 |
| middle  |                                      0.736 |                               0.615 |                             0.118 |                           0.039 |
| late    |                                      0.733 |                               0.515 |                             0.106 |                           0.032 |

Eval set (400 problems x 8 samples, temp 1.0): format vs correctness by step.
pass@1 = P(####) x P(correct | ####).

|   step |   pass@1 (temp 1) |   P(####) |   P(correct | ####) |   mean tokens |   stopped at a sentence end, no #### |   stopped inside a calculator call |   stopped mid-sentence |   stopped right after a calculator result |   truncated (256 tokens) |
|-------:|------------------:|----------:|--------------------:|--------------:|-------------------------------------:|-----------------------------------:|-----------------------:|------------------------------------------:|-------------------------:|
|      0 |             0.019 |     0.420 |               0.046 |       183.035 |                                0.360 |                              0.000 |                  0.006 |                                     0.001 |                    0.214 |
|     60 |             0.098 |     0.883 |               0.111 |        77.807 |                                0.003 |                              0.004 |                  0.098 |                                     0.010 |                    0.002 |
|    120 |             0.117 |     0.828 |               0.141 |        88.874 |                                0.002 |                              0.011 |                  0.147 |                                     0.009 |                    0.002 |
|    180 |             0.119 |     0.688 |               0.173 |        78.271 |                                0.003 |                              0.011 |                  0.267 |                                     0.030 |                    0.000 |
|    240 |             0.138 |     0.743 |               0.186 |        78.043 |                                0.005 |                              0.030 |                  0.175 |                                     0.047 |                    0.000 |
|    300 |             0.144 |     0.745 |               0.193 |        75.893 |                                0.005 |                              0.040 |                  0.142 |                                     0.067 |                    0.000 |
|    360 |             0.142 |     0.616 |               0.230 |        73.436 |                                0.006 |                              0.026 |                  0.277 |                                     0.075 |                    0.001 |
|    420 |             0.152 |     0.762 |               0.200 |        76.683 |                                0.003 |                              0.016 |                  0.169 |                                     0.048 |                    0.000 |

Eval problems by solve rate, step 0 -> step 420 (pass@8: 0.117 -> 0.335):

| step 0   |   0/8 |   <50% |   >=50% |   8/8 |
|:---------|------:|-------:|--------:|------:|
| 0/8      |   253 |     67 |      25 |     8 |
| <50%     |    13 |     11 |      13 |    10 |
| >=50%    |     0 |      0 |       0 |     0 |
| 8/8      |     0 |      0 |       0 |     0 |

Counterfactual: the baseline's rollouts re-scored with each reward in gsm8k_rewards.REWARDS

|          |   groups with zero signal |   all-wrong groups that get signal |   mean |advantage| |   mean reward of wrong samples |
|:---------|--------------------------:|-----------------------------------:|-------------------:|-------------------------------:|
| correct  |                     0.513 |                              0.000 |              0.144 |                          0.000 |
| format   |                     0.093 |                              0.859 |              0.163 |                          0.069 |
| process  |                     0.115 |                              0.812 |              0.174 |                          0.054 |
| combined |                     0.038 |                              0.971 |              0.188 |                          0.123 |

Error categories:

| error                                                  |   share of wrong samples |
|:-------------------------------------------------------|-------------------------:|
| wrong setup (right arithmetic on the wrong expression) |                    0.419 |
| no #### (stopped mid-sentence)                         |                    0.218 |
| stopped at an intermediate step                        |                    0.090 |
| wrong reasoning (other)                                |                    0.085 |
| no #### (stopped at a calculator call/result)          |                    0.075 |
| copied a number from the question                      |                    0.039 |
| close (within 10%)                                     |                    0.023 |
| arithmetic error (wrong sum in text, not calculator)   |                    0.021 |
| unit/scale error (x10, x100, x60...)                   |                    0.014 |
| no #### (finished text without an answer line)         |                    0.009 |
| no calculator use (wrong reasoning)                    |                    0.003 |
| truncated (ran out of tokens)                          |                    0.003 |
| sign error                                             |                    0.000 |
| format mismatch (numerically equal)                    |                    0.000 |

Error categories by phase:

| phase   |   arithmetic error (wrong sum in text, not calculator) |   close (within 10%) |   copied a number from the question |   format mismatch (numerically equal) |   no #### (finished text without an answer line) |   no #### (stopped at a calculator call/result) |   no #### (stopped mid-sentence) |   no calculator use (wrong reasoning) |   sign error |   stopped at an intermediate step |   truncated (ran out of tokens) |   unit/scale error (x10, x100, x60...) |   wrong reasoning (other) |   wrong setup (right arithmetic on the wrong expression) |
|:--------|-------------------------------------------------------:|---------------------:|------------------------------------:|--------------------------------------:|-------------------------------------------------:|------------------------------------------------:|---------------------------------:|--------------------------------------:|-------------:|----------------------------------:|--------------------------------:|---------------------------------------:|--------------------------:|---------------------------------------------------------:|
| early   |                                                  0.038 |                0.024 |                               0.045 |                                 0.000 |                                            0.019 |                                           0.029 |                            0.152 |                                 0.008 |        0.000 |                             0.102 |                           0.009 |                                  0.015 |                     0.100 |                                                    0.458 |
| middle  |                                                  0.015 |                0.022 |                               0.036 |                                 0.000 |                                            0.003 |                                           0.092 |                            0.249 |                                 0.001 |        0.000 |                             0.083 |                           0.000 |                                  0.013 |                     0.083 |                                                    0.402 |
| late    |                                                  0.009 |                0.023 |                               0.036 |                                 0.000 |                                            0.005 |                                           0.107 |                            0.254 |                                 0.002 |        0.000 |                             0.084 |                           0.000 |                                  0.014 |                     0.071 |                                                    0.396 |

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
|         0 |   0.183 |    0.153 |  0.185 |
|         1 |   0.211 |    0.152 |  0.262 |
|         2 |   0.189 |    0.198 |  0.219 |
|         3 |   0.165 |    0.206 |  0.192 |
|         4 |   0.203 |    0.226 |  0.184 |
|         5 |   0.174 |    0.160 |  0.147 |
|         6 |   0.191 |    0.174 |  0.245 |
|         7 |   0.139 |    0.109 |  0.151 |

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

- **arithmetic error (wrong sum in text, not calculator)** (ref 49, pred 13): Heather is going to sew 150 aprons that are to be used for a kiddie crew program. She already was able to sew  13 aprons, and today, she sewed three times as many aprons. How many aprons should she sew tomorrow if she wants to sew half of the remaini → `Heather currently has 13 + 3 * 150 = <|python_start|>13+150<|python_end|><|output_start|>163<|output_end|>163 aprons. So, Heather needs 150 - 163 = <|python_start|>150-163<|python_end|><|output_start|>-13<|output_end|>-13 more aprons. #### 13`
- **close (within 10%)** (ref 98, pred 105): Cowboy Mickey and cowgirl Minnie train horses for a living.  On average, Mickey mounts six less than twice as many horses per day as does Minnie,  while Minnie mounts three more horses per day than there are days in a week.  How many horses does Mick → `Twice as many horses as Minnie mounts per day is 6 x 2 = <|python_start|>6*2<|python_end|><|output_start|>12<|output_end|>12 horses. So, Mickey mounts 12 + 3 = <|python_start|>12+3<|python_end|><|output_start|>15<|output_end|>15 horses per day. In a week, there are 7 days, so Mickey mounts 15 x 7 = <|python_start|>15*7<|python_end|><|output_start|>105<|output_end|>105 horses. #### 105`
- **copied a number from the question** (ref 18, pred 3): A truck driver’s heavy semi truck can go 3 miles per gallon of gas. The truck driver needs to put gas in his truck at one gas station, but wants to put the minimum amount he needs to get him to a much cheaper gas station 90 miles away. He already has → `The truck driver will need 12 - 3 = <|python_start|>12-3<|python_end|><|output_start|>9<|output_end|>9 gallons of gas to go 90 miles. The truck driver already has 12 / 2 = <|python_start|>12/2<|python_end|><|output_start|>6.0<|output_end|>6.0 gallons of gas in his tank. The truck driver will need 9 - 6 = <|python_start|>9-6<|python_end|><|output_start|>3<|output_end|>3 more gallons of gas. #### 3`
- **format mismatch (numerically equal)** (ref 3, pred 3.0): Niko has bought 9 pairs of socks that cost $2 each and plans to resell them. He wants to gain 25% profit from four of the pairs of socks and $0.2 profit each for the other 5 pairs of socks. How much will his total profit be? → `Niko will earn $2 x 25/100 = $<|python_start|>2*25/100<|python_end|><|output_start|>0.5<|output_end|>0.5 profit for each of the first four pairs of socks. So, the earnings for each pair of socks is $0.5 x 4 = $<|python_start|>0.5*4<|python_end|><|output_start|>2.0<|output_end|>2.0. His earnings for the fifth pair of socks are $0.2 x 5 = $<|python_start|>0.2*5<|python_end|><|output_start|>1.0<|outp`
- **no #### (finished text without an answer line)** (ref 3, pred nan): When Harriett vacuumed the sofa and chair she found 10 quarters, 3 dimes, 3 nickels, and 5 pennies.  How much money did Harriett find? → `She found 10 quarters, 3 dimes, 3 nickels, and 5 pennies so she found 10+3+3+5 = <|python_start|>10+3+3+5<|python_end|><|output_start|>21<|output_end|>21 items All her items cost $21, so Harriett found $21 total cost.`
- **no #### (stopped at a calculator call/result)** (ref 10, pred nan): There are 55 people at the track meet. 30 of them are boys, and the rest are girls. Three fifths of the girls have long hair, and the rest have short hair. How many girls have short hair? → `There are 55 - 30 = <|python_start|>55-30<|python_end|><|output_start|>25<|output_end|>25 girls at the track meet. There are (25 / 3) x 100% = <|python_start|>25/3*100<|python_end|><|output_start|>833.3333333333334<|output_end|>83`
- **no #### (stopped mid-sentence)** (ref 5, pred nan): Tina made a large pan of brownies and cut it into 24 pieces.  She had one with lunch and dinner every day for 5 days.  Her husband snagged one per day for 5 days to take to work.  They shared 4 with dinner guests.  How many brownies were left? → `Tina made 24 x 5 days = <|python_start|>24*5<|python_end|><|output_start|>120<|output_end|>120 brownies. Her husband snagged 1 x 5 days = <|python_start|>1*5<|python_end|><|output_start|>5<|output_end|>5 brownies per day. They shared 4 x 4 = <|python_start|>4*4<|python_end|><|output_start|>16<|output_end|>16 brownies. After her husband took away some, there were 120 - 16 - `
- **no calculator use (wrong reasoning)** (ref 45, pred 5): The total number of years in a century is the same as the number of marbles Gideon has. If he gives 3/4 of the marbles to his sister and multiples the number of remaining marbles by 2, he gets his age five years from now. How old is Gideon now? → `Gideon has 3/4* the number of marbles as of his age, which is 3/4* the total number of marbles in a century, or 9 marbles. Gideon gives his sister 3/4* the number of marbles he has, which is 9 marbles. After giving his sister his age, Gideon is 5 years old. #### 5`
- **sign error** (ref 25, pred -25): Leila went to the supermarket to buy food for the Christmas party. She bought apples for 5€, sugar for 3€ and carrots for 17€. She paid with a 50€ bill. How much money does the saleswoman return to her? → `In total, Leila spent 5 + 3 + 17 = <|python_start|>5+3+17<|python_end|><|output_start|>25<|output_end|>25€ on food. The saleswoman should return 25 - 50 = <|python_start|>25-50<|python_end|><|output_start|>-25<|output_end|>-25€ to her. #### -25`
- **stopped at an intermediate step** (ref 12, pred 6): Last night, Olive charged her phone for 10 hours. Assuming each hour of charge lasts the phone 2 hours of use, calculate the total time Olive would be able to use her phone before it goes off if she charges it for 3/5 of the time she charged the phon → `If Olive charged her phone for 10 hours, the phone would have lasted 10*2= <|python_start|>10*2<|python_end|><|output_start|>20<|output_end|>20 hours. If she charges it for 3/5 of the time she charged the phone last night, she would have used 3/5*20= <|python_start|>3/5*20<|python_end|><|output_start|>12.0<|output_end|>12.0 hours. Since the phone goes off at 2 hours from a full charge, Olive would`
- **truncated (ran out of tokens)** (ref 14, pred nan): Pat’s computer password is made up of several kinds of alphanumeric and symbol characters for security. He uses a string of eight random lowercase letters, a string half that length of alternating upper case letters and numbers, and one symbol on eac → `The lowercase letters are 8 / 2 = <|python_start|>8/2<|python_end|><|output_start|>4.0<|output_end|>4.0 characters long. The alternating uppercase letters are A A B A C T A C L A L E C R A R E T A E R S C T C T A The numbers are 1  2  3  4  5  6  7  8  9  10 11 12 13 14 15 16 20 25 30 35 50 60 70 75 80 90 100 125 150 211 311 551 600 855 1100 171 237 318 529 641 915 1234 1880 1380 1530 1750 2000 31`
- **unit/scale error (x10, x100, x60...)** (ref 12, pred 1200): Every ten minutes during sunset, the sky changes to a new color. How many colors did the sky turn over the two hours of a long summer sunset if each hour is sixty minutes long? → `At 60 minutes per hour, the sky changes color every 2 * 60 = <|python_start|>60*2<|python_end|><|output_start|>120<|output_end|>120 minutes. During the two hours of sunset, the sky turned 120 * 10 = <|python_start|>120*10<|python_end|><|output_start|>1200<|output_end|>1200 colors. #### 1200`
- **wrong reasoning (other)** (ref 50, pred 141): A car manufacturing company that produces 100 cars per month wants to increase its production to reach 1800 cars per year. How many cars should the company add to the monthly production rate to reach that target? → `The target car production is 1800 cars per year. The car manufacturing company wants to increase its production to 1800 - 100 = <|python_start|>1800-100<|python_end|><|output_start|>1700<|output_end|>1700 cars per month. So, the company should add 1700/12 = <|python_start|>1700/12<|python_end|><|output_start|>141.66666666666666<|output_end|>141.666666666666667 cars per month to its current monthly`
- **wrong setup (right arithmetic on the wrong expression)** (ref 30, pred 38): Marianne was 20 years old when Bella was 8 years old. How old will Marianne be when Bella turns 18? → `Since Bella was 8 years old when Marianne was 20, that means she was 20 - 8 = <|python_start|>20-8<|python_end|><|output_start|>12<|output_end|>12 years old when Marianne was 8 years old. So, Marianne is 20 + 12 = <|python_start|>20+12<|python_end|><|output_start|>32<|output_end|>32 years old now. Bella turns 18 in 18 - 12 = <|python_start|>18-12<|python_end|><|output_start|>6<|output_end|>6 years`