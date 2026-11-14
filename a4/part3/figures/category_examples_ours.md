# ours: 3 random wrong samples per error category

Rules are checked in the order of `error_category`; the first match wins.

## arithmetic error (wrong sum in text, not calculator) (2037 samples, 2.1%)

- step 243, problem 3893, ref **49**, pred **13**
  - Q: Heather is going to sew 150 aprons that are to be used for a kiddie crew program. She already was able to sew  13 aprons, and today, she sewed three times as many aprons. How many aprons should she sew tomorrow if she wants to sew half of the remaining number of aprons needed?
  - A: `Heather currently has 13 + 3 * 150 = <|python_start|>13+150<|python_end|><|output_start|>163<|output_end|>163 aprons. So, Heather needs 150 - 163 = <|python_start|>150-163<|python_end|><|output_start|>-13<|output_end|>-13 more aprons. #### 13`

- step 73, problem 1168, ref **21**, pred **65**
  - Q: There is a massive rainstorm lasting 4 days.  There is an area that collects water to prevent flooding in the area.  It ends up overflowing on the 4th day.  The area can hold the equivalent of 6 feet of rain.  It can also drain out the equivalent of 3 inches of rain per day to the nearby river without causing problems.  The first day it rained 10 inches.  The second day it rained twice that much.  On the third day, it rained 50% more than the second day.  It flooded the fourth day before getting a chance to do any of the draining.  What is the minimum amount it rained on the fourth day?
  - A: `The second day it rained twice the amount as the third day's 50/100*2=<|python_start|>50/100*2<|python_end|><|output_start|>1.0<|output_end|>1.0 On the third day it rained 50% more than the second day's 1+1=<|python_start|>1+50<|python_end|><|output_start|>51<|output_end|>51 inches The total amount of rain that overflowed the 4th day is 10+6+1+51=<|python_start|>10+6+1+51<|python_end|><|output_start|>68<|output_end|>68 inches The minimum amount of rain it rained on the fourth day is 68-3=<|python_start|>68-3<|python_end|><|output_start|>65<|output_end|>65 inches #### 65`

- step 162, problem 2606, ref **184**, pred **75**
  - Q: When doing her exercises, Mairead runs for 40 miles, walks for 3/5 times as many miles as she ran, and walks for five times the number of miles she jogged. Calculate the total distance Mairead has covered while doing her exercises.
  - A: `When doing her exercises, Mairead runs for 40 miles. If she jogged 3/5 times as many miles as she ran, she jogged 3/5 * 40 = 12 miles. The total distance Mairead has covered is 40 + 12 + 5 = 62 miles. So, Mairead has covered a total of 62 + 5 = 75 miles while doing her exercises. #### 75`

## close (within 10%) (2195 samples, 2.3%)

- step 433, problem 6941, ref **98**, pred **105**
  - Q: Cowboy Mickey and cowgirl Minnie train horses for a living.  On average, Mickey mounts six less than twice as many horses per day as does Minnie,  while Minnie mounts three more horses per day than there are days in a week.  How many horses does Mickey Mount per week?
  - A: `Twice as many horses as Minnie mounts per day is 6 x 2 = <|python_start|>6*2<|python_end|><|output_start|>12<|output_end|>12 horses. So, Mickey mounts 12 + 3 = <|python_start|>12+3<|python_end|><|output_start|>15<|output_end|>15 horses per day. In a week, there are 7 days, so Mickey mounts 15 x 7 = <|python_start|>15*7<|python_end|><|output_start|>105<|output_end|>105 horses. #### 105`

- step 411, problem 6581, ref **30**, pred **33**
  - Q: Ken buys gummy vitamins.  They are usually $15.00 per bottle at his grocery store, but they are currently 20% off.  On top of that, he has 3 $2.00 coupons.  How much will 3 bottles cost?
  - A: `The vitamins are $15.00 a bottle and are currently 20% off, so that’s 15*.20 = $<|python_start|>15*.20<|python_end|><|output_start|>3.0<|output_end|>3.0. The vitamins cost $15.00 + $3.0 = $<|python_start|>15+3<|python_end|><|output_start|>18<|output_end|>18. After the coupons, the final price will be 15.00 + $18 = $<|python_start|>15+18<|python_end|><|output_start|>33<|output_end|>33. #### 33`

- step 428, problem 6851, ref **50**, pred **48**
  - Q: Fran is in charge of counting votes for the book club's next book, but she always cheats so her favorite gets picked. Originally, there were 10 votes for Game of Thrones, 12 votes for Twilight, and 20 votes for The Art of the Deal. Fran throws away 80% of the votes for The Art of the Deal and half the votes for Twilight. What percentage of the altered votes were for Game of Thrones?
  - A: `First find the number of votes for The Art of the Deal: 20 votes * 80% = <|python_start|>20*80*.01<|python_end|><|output_start|>16.0<|output_end|>16.0 votes. Then add the votes for Twilight: 12 votes + 16 votes = <|python_start|>12+16<|python_end|><|output_start|>28<|output_end|>28 votes. Then divide the total altered votes by the original number of votes and add up the votes for Game of Thrones: 20 votes + 28 votes = <|python_start|>20+28<|python_end|><|output_start|>48<|output_end|>48 votes. #### 48`

## copied a number from the question (3775 samples, 3.9%)

- step 247, problem 3960, ref **18**, pred **3**
  - Q: A truck driver’s heavy semi truck can go 3 miles per gallon of gas. The truck driver needs to put gas in his truck at one gas station, but wants to put the minimum amount he needs to get him to a much cheaper gas station 90 miles away. He already has 12 gallons of gas in his tank. How many more gallons does the truck driver need to put in his semi to make it to the cheaper gas station?
  - A: `The truck driver will need 12 - 3 = <|python_start|>12-3<|python_end|><|output_start|>9<|output_end|>9 gallons of gas to go 90 miles. The truck driver already has 12 / 2 = <|python_start|>12/2<|python_end|><|output_start|>6.0<|output_end|>6.0 gallons of gas in his tank. The truck driver will need 9 - 6 = <|python_start|>9-6<|python_end|><|output_start|>3<|output_end|>3 more gallons of gas. #### 3`

- step 451, problem 7227, ref **120**, pred **30**
  - Q: During his summer break, Luke catches 2 fish every day for 30 days.  If each fish gives him 2 fillets, then how many fish fillets does he have?
  - A: ` caught 2 fish every day for 30 days is equivalent to 2*30=<|python_start|>2*30<|python_end|><|output_start|>60<|output_end|>60 fish. If each fish fillet gives him 2 fillets, then he has 60/2=<|python_start|>60/2<|python_end|><|output_start|>30.0<|output_end|>30.0 fillets. #### 30`

- step 319, problem 5118, ref **15**, pred **40**
  - Q: Lyka wants to buy a smartphone worth $160 but she only has $40 at the moment. She plans to save an equal amount of money per week for two months for the remaining amount that she needs. How much should she save per week?
  - A: `Lyka will have 2 x $40 = $<|python_start|>2*40<|python_end|><|output_start|>80<|output_end|>80 after two months. So, Lyka will save a total of $80 - $40 = $<|python_start|>80-40<|python_end|><|output_start|>40<|output_end|>40 per week. #### 40`

## format mismatch (numerically equal) (2 samples, 0.0%)

- step 0, problem 15, ref **3**, pred **3.0**
  - Q: Niko has bought 9 pairs of socks that cost $2 each and plans to resell them. He wants to gain 25% profit from four of the pairs of socks and $0.2 profit each for the other 5 pairs of socks. How much will his total profit be?
  - A: `Niko will earn $2 x 25/100 = $<|python_start|>2*25/100<|python_end|><|output_start|>0.5<|output_end|>0.5 profit for each of the first four pairs of socks. So, the earnings for each pair of socks is $0.5 x 4 = $<|python_start|>0.5*4<|python_end|><|output_start|>2.0<|output_end|>2.0. His earnings for the fifth pair of socks are $0.2 x 5 = $<|python_start|>0.2*5<|python_end|><|output_start|>1.0<|output_end|>1.0. Therefore, his total profit will be $2.0 + $1.0 = $<|python_start|>2.0+1.0<|python_end|><|output_start|>3.0<|output_end|>3.0. #### 3.0`

- step 0, problem 10, ref **2**, pred **2.0**
  - Q: Trace has five shopping bags that weigh the same amount as Gordon’s two shopping bags. One of Gordon’s shopping bags weighs three pounds and the other weighs seven. Trace’s shopping bags all weigh the same amount. How many pounds does one of Trace’s bags weigh?
  - A: `Gordon’s bags weigh 3 + 7 = <|python_start|>3+7<|python_end|><|output_start|>10<|output_end|>10 pounds. Trace’s five bags all weigh the same amount so each bag weighs 10 / 5 = <|python_start|>10/5<|python_end|><|output_start|>2.0<|output_end|>2.0 pounds. #### 2.0`

## no #### (finished text without an answer line) (857 samples, 0.9%)

- step 83, problem 1336, ref **3**, pred **nan**
  - Q: When Harriett vacuumed the sofa and chair she found 10 quarters, 3 dimes, 3 nickels, and 5 pennies.  How much money did Harriett find?
  - A: `She found 10 quarters, 3 dimes, 3 nickels, and 5 pennies so she found 10+3+3+5 = <|python_start|>10+3+3+5<|python_end|><|output_start|>21<|output_end|>21 items All her items cost $21, so Harriett found $21 total cost.`

- step 46, problem 739, ref **65**, pred **nan**
  - Q: Anais has 30 more toys than Kamari. There are 160 toys altogether. How many toys are there in Kamari's box?
  - A: `Let x be the number of toys Kamari has. Anais has x + 30 toys. 160 = x + 30 + x + 30 75 = x + 30 + x + 30 + 30 90 = x + 30 + x + 30 + 30 160 = x + 30 + x + 30 + 30 Combining like terms, we get 170 = x + 30 + x + 30 + 30 Simplifying, we get 180 = x + 30 + x + 30 + 30 Combining like terms, we get 200 = x + 30 + x + 30 + 30 Subtracting 30 from both sides, we get 150 = x + 30 + x + 30 + 30 Combining like terms, we get 210 = x + 30 + x + 30 + 30 In the end, 210 = x + 30 + x + 30 + 30 + 30, so x = 156.`

- step 3, problem 57, ref **228**, pred **nan**
  - Q: A single train car can carry 60 passengers. A 747 airplane can carry 366 passengers. How many more passengers can a train with 16 cars carry than 2 airplanes?
  - A: `To find the difference, we first need to calculate the total number of passengers each type of train car can carry.   The single train car can carry 60 passengers in 60 cars. The 747 airplane can carry 366 passengers. The train car with 16 cars can carry a total of 60 (car-car) + 366 (airplane car-car-car) = 1216 passengers.   Now, let's compare these numbers to determine which car-car-car-car scenario is more desirable. A single car-car-car-car scenario could carry 16 more passengers than 2 airplanes, making the single car-car-car-car scenario more desirable, but we also need to consider other factors like costs, available seating, and fuel efficiency if fuel has not been factored into the comparison.`

## no #### (stopped at a calculator call/result) (7259 samples, 7.5%)

- step 388, problem 6222, ref **10**, pred **nan**
  - Q: There are 55 people at the track meet. 30 of them are boys, and the rest are girls. Three fifths of the girls have long hair, and the rest have short hair. How many girls have short hair?
  - A: `There are 55 - 30 = <|python_start|>55-30<|python_end|><|output_start|>25<|output_end|>25 girls at the track meet. There are (25 / 3) x 100% = <|python_start|>25/3*100<|python_end|><|output_start|>833.3333333333334<|output_end|>83`

- step 117, problem 1881, ref **21**, pred **nan**
  - Q: Mr. John jogs for 1 hour 30 minutes in the morning every day. How much time (in hours) will he have spent jogging after two weeks?
  - A: `In a week, Mr. John jogs for 1 hour 30 minutes/day x 7 days = <|python_start|><|python_start|>`

- step 268, problem 4290, ref **28980**, pred **nan**
  - Q: This morning, farmer Rita's workers collected 30,000 gallons of milk and chilled it in a storage tank. They then spent the next 4 hours pumping milk at a rate of 2,880 gallons/hour from the storage tank into a milk tanker. For the next 7 hours, the workers added more milk into the storage tank, at a rate of 1,500 gallons per hour. How many gallons of milk were left in the storage tank?
  - A: `After 4 hours pumping milk, there were 30,000/4=<|python_start|>30000/4<|python_end|><|output_start|>7500.0<|output_end|>7500.0 gallons of milk left. After 7 hours, the workers added 7500/1,500=<|python_start|>7500/`

## no #### (stopped mid-sentence) (21018 samples, 21.8%)

- step 390, problem 6247, ref **5**, pred **nan**
  - Q: Tina made a large pan of brownies and cut it into 24 pieces.  She had one with lunch and dinner every day for 5 days.  Her husband snagged one per day for 5 days to take to work.  They shared 4 with dinner guests.  How many brownies were left?
  - A: `Tina made 24 x 5 days = <|python_start|>24*5<|python_end|><|output_start|>120<|output_end|>120 brownies. Her husband snagged 1 x 5 days = <|python_start|>1*5<|python_end|><|output_start|>5<|output_end|>5 brownies per day. They shared 4 x 4 = <|python_start|>4*4<|python_end|><|output_start|>16<|output_end|>16 brownies. After her husband took away some, there were 120 - 16 - `

- step 245, problem 3927, ref **128**, pred **nan**
  - Q: A store offers a $2 discount for every $10 purchase on any item in the store. Kataleya went to the store and bought 400 peaches sold at forty cents each. Calculate the total amount of money she paid at the store for the fruits.
  - A: `The total cost for the peaches is 400*$0.40 = $<|python_start|>400*0.4<|python_end|><|output_start|>160.0<|output_end|>160.0. The total amount of money Kataleya paid at the store for the fruits is $160`

- step 276, problem 4419, ref **277**, pred **nan**
  - Q: Mr. Curtis has 325 chickens on his farm where 28 are roosters and the rest are hens. Twenty hens do not lay eggs while the rest of the hens do. How many egg-laying hens does Mr. Curtis have on his farm?
  - A: `Mr. Curtis has 325 - 28 = <|python_start|>325-28<|python_end|><|output_start|>297<|output_end|>297 hens. Out of the 297 hens, only 297 - `

## no calculator use (wrong reasoning) (329 samples, 0.3%)

- step 69, problem 1105, ref **45**, pred **5**
  - Q: The total number of years in a century is the same as the number of marbles Gideon has. If he gives 3/4 of the marbles to his sister and multiples the number of remaining marbles by 2, he gets his age five years from now. How old is Gideon now?
  - A: `Gideon has 3/4* the number of marbles as of his age, which is 3/4* the total number of marbles in a century, or 9 marbles. Gideon gives his sister 3/4* the number of marbles he has, which is 9 marbles. After giving his sister his age, Gideon is 5 years old. #### 5`

- step 136, problem 2176, ref **9**, pred **2**
  - Q: A movie ticket for an adult costs $8, and a child's ticket costs $3. One adult is taking a group of children to the movies. She has $35. How many children can she take with her to the movies?
  - A: `Let x represent the number of children on the adult's ticket. So the total cost for the adult is 8x and the total cost for the children is 3x. The cost of the children is x + 3x = $8. So the equation is 8x + 3x = 8. Combining like terms, we get 4x = 8. Dividing both sides by 4x, we get x = 2. So the number of children the adult can take with her is 2. #### 2`

- step 336, problem 5377, ref **12**, pred **20**
  - Q: If Ken's house is twice as far from Dawn's house as Mary's house along a certain road, and Ken's house is 4 miles away from Dawn's house along this same road, how much distance (in miles) will Ken cover if he goes from his house to Dawn's house, then Mary's, then back to Dawn's before going back to his own house?
  - A: `Ken's house is 4 miles away from Dawn's house. He goes from Dawn's house to Mary's house, which is 4 miles away. He goes back to Dawn's house, which is 4 miles away. He goes back to Mary's house, which is 4 miles away. He goes back to Dawn's house, which is 4 miles away. So, Ken will cover a total of 4 + 4 + 4 + 4 miles = 20 miles. #### 20`

## sign error (11 samples, 0.0%)

- step 155, problem 2492, ref **25**, pred **-25**
  - Q: Leila went to the supermarket to buy food for the Christmas party. She bought apples for 5€, sugar for 3€ and carrots for 17€. She paid with a 50€ bill. How much money does the saleswoman return to her?
  - A: `In total, Leila spent 5 + 3 + 17 = <|python_start|>5+3+17<|python_end|><|output_start|>25<|output_end|>25€ on food. The saleswoman should return 25 - 50 = <|python_start|>25-50<|python_end|><|output_start|>-25<|output_end|>-25€ to her. #### -25`

- step 236, problem 3787, ref **-7**, pred **7**
  - Q: Three days' temperatures were recorded for Bucyrus, Ohio. The temperatures were -14 degrees Fahrenheit, -8 degrees Fahrenheit, and +1 degree Fahrenheit. What was the average number of degrees (Fahrenheit) in Bucyrus, Ohio on the 3 days recorded?
  - A: `-14 + 8 + 1 = <|python_start|>-14+8+1<|python_end|><|output_start|>-5<|output_end|>-5 degrees Fahrenheit were recorded on the three days. The total number of degrees is 3 days * -5 degrees = <|python_start|>3*-5<|python_end|><|output_start|>-15<|output_end|>-15 degrees. The average temperature is 15 degrees / <|python_start|>15/2<|python_end|><|output_start|>7.5<|output_end|>7.5 degrees Fahrenheit. #### 7`

- step 155, problem 2492, ref **25**, pred **-25**
  - Q: Leila went to the supermarket to buy food for the Christmas party. She bought apples for 5€, sugar for 3€ and carrots for 17€. She paid with a 50€ bill. How much money does the saleswoman return to her?
  - A: `In total, Leila spent 5€ + 3€ + 17€ = <|python_start|>5+3+17<|python_end|><|output_start|>25<|output_end|>25€ for the food. So, the saleswoman must return her 25€ - 50€ = <|python_start|>25-50<|python_end|><|output_start|>-25<|output_end|>-25€. #### -25`

## stopped at an intermediate step (8639 samples, 9.0%)

- step 411, problem 6589, ref **12**, pred **6**
  - Q: Last night, Olive charged her phone for 10 hours. Assuming each hour of charge lasts the phone 2 hours of use, calculate the total time Olive would be able to use her phone before it goes off if she charges it for 3/5 of the time she charged the phone last night.
  - A: `If Olive charged her phone for 10 hours, the phone would have lasted 10*2= <|python_start|>10*2<|python_end|><|output_start|>20<|output_end|>20 hours. If she charges it for 3/5 of the time she charged the phone last night, she would have used 3/5*20= <|python_start|>3/5*20<|python_end|><|output_start|>12.0<|output_end|>12.0 hours. Since the phone goes off at 2 hours from a full charge, Olive would be able to use 12/2= <|python_start|>12/2<|python_end|><|output_start|>6.0<|output_end|>6.0 hours before it goes off. #### 6`

- step 167, problem 2682, ref **10**, pred **9**
  - Q: Martha has 19 butterflies in her collection. She has twice as many blue butterflies as yellow butterflies. The rest of her butterflies are black. If Martha has 6 blue butterflies, how many black butterflies does she have?
  - A: `Martha has 6/2=<|python_start|>6/2<|python_end|><|output_start|>3.0<|output_end|>3.0 yellow and blue butterflies. So, Martha has 6+3=<|python_start|>6+3<|python_end|><|output_start|>9<|output_end|>9 black and blue butterflies. #### 9`

- step 217, problem 3483, ref **15**, pred **60**
  - Q: Mabel is counting sharks in the ocean. She knows that of the fish that she sees, 25% will be sharks and 75% will be another type of fish. On day one she counts 15 fish. On day 2 she counts three times as many. How many sharks did she count over those two days?
  - A: `On day one, Mabel counts 15 fish. On day two, she counts 3 times as many, so she counts 15 * 3 = <|python_start|>15*3<|python_end|><|output_start|>45<|output_end|>45 fish. In total, Mabel counts 15 + 45 = <|python_start|>15+45<|python_end|><|output_start|>60<|output_end|>60 fish over those two days. #### 60`

## truncated (ran out of tokens) (322 samples, 0.3%)

- step 20, problem 327, ref **14**, pred **nan**
  - Q: Pat’s computer password is made up of several kinds of alphanumeric and symbol characters for security. He uses a string of eight random lowercase letters, a string half that length of alternating upper case letters and numbers, and one symbol on each end of the password. How many characters in all is Pat‘s computer password?
  - A: `The lowercase letters are 8 / 2 = <|python_start|>8/2<|python_end|><|output_start|>4.0<|output_end|>4.0 characters long. The alternating uppercase letters are A A B A C T A C L A L E C R A R E T A E R S C T C T A The numbers are 1  2  3  4  5  6  7  8  9  10 11 12 13 14 15 16 20 25 30 35 50 60 70 75 80 90 100 125 150 211 311 551 600 855 1100 171 237 318 529 641 915 1234 1880 1380 1530 1750 2000 3170 561 675 730 1080 1400 2000 318 348 557 2200 389 469 987 1280 1300 1575 1500 1650 2000 318 34`

- step 81, problem 1304, ref **407**, pred **nan**
  - Q: Remi wants to drink more water. He has a refillable water bottle that holds 20 ounces of water. That week Remi refills the bottle 3 times a day and drinks the whole bottle each time except for twice when he accidentally spills 5 ounces the first time and 8 ounces the second time. In 7 days how many ounces of water does Remi drink?
  - A: `Remi drinks the same amount of water every day except for two spills. Over 7 days, Remi drinks 3 * 7 - 5 * 2 - 8 * 2 = 3 * 21 - 10 * 2 - 8 * 2 = 3 * 21 - 10 * 2 - 8 * 2 = 3 * 21 - 10 * 2 - 8 * 2 = 3 * 21 - 10 * 2 - 8 * 2 = 3 * 21 - 10 * 2 - 8 * 2 = 3 * 21 - 10 * 2 - 8 * 2 = 3 * 21 - 10 * 2 - 8 * 2 = 3 * 21 - 10 * 2 - 8 * 2 = 3 * 21 - 10 * 2 - 8 * 2 = 3 * 21 - 10 * 2 - 8 * 2 = 3 * 21 - 10 * 2 - 8 * 2 = 3 * 21 - 10 * 2 - 8 * 2`

- step 1, problem 24, ref **3**, pred **nan**
  - Q: Peter has a plan to take his family on a vacation to Germany. He needs $5,000 to cover all the spending for the travel, and he has $2,900 in savings right now. If he can save up $700 each month, how many months does he need to wait to reach his goal?
  - A: `Peter needs $5,000 to cover the entire cost of the vacation, so to find the number of months he needs to wait, we first must determine the total cost of the vacation.  Since Peter has $2,900 in savings right now and his goal is to take his family on a trip to Germany, the vacation cost will be the total savings amount minus the goal amount ($5,000).  Let x be the time he needs to wait to reach his goal. We know that Peter can save up $700 per month, so the total savings amount is x*$700.  The goal ($5,000) is equal to x*$700.  We set up the equation x* = $5,000:  $5,000 = x*$700  Now we can solve for x:  $5,000 = x*$700  To isolate x, we divide both sides by $700:  $5,000 / $700 = x*$700 / $700  Now we can solve for x:  $5,000 / $700 = $700  x = 35 months  So, Peter needs to wait $35 months to take`

## unit/scale error (x10, x100, x60...) (1364 samples, 1.4%)

- step 220, problem 3535, ref **12**, pred **1200**
  - Q: Every ten minutes during sunset, the sky changes to a new color. How many colors did the sky turn over the two hours of a long summer sunset if each hour is sixty minutes long?
  - A: `At 60 minutes per hour, the sky changes color every 2 * 60 = <|python_start|>60*2<|python_end|><|output_start|>120<|output_end|>120 minutes. During the two hours of sunset, the sky turned 120 * 10 = <|python_start|>120*10<|python_end|><|output_start|>1200<|output_end|>1200 colors. #### 1200`

- step 360, problem 5762, ref **3000**, pred **3**
  - Q: Tobias went to a swimming pool for 3 hours. Swimming every 100 meters took him 5 minutes, but every 25 minutes he had to take a 5-minute pause. How many meters did Tobias swim during his visit to the swimming pool?
  - A: `Tobias took 3 x 5 = <|python_start|>3*5<|python_end|><|output_start|>15<|output_end|>15 minutes for swimming. Since he took a 5-minute pause every 25 minutes, that is 15/25= <|python_start|>15/25<|python_end|><|output_start|>0.6<|output_end|>0.6 intervals. So, Tobias swam 0.6 x 5 = <|python_start|>0.6*5<|python_end|><|output_start|>3.0<|output_end|>3.0 meters during his visit. #### 3`

- step 247, problem 3955, ref **15**, pred **1500**
  - Q: George wants to borrow $100 from a loan shark. The finance fee starts at 5% and doubles every week. If George plans to borrow for 2 weeks, how much in fees will he have to pay?
  - A: `After the first week, George will be charged 5% * $100 = $<|python_start|>5*100<|python_end|><|output_start|>500<|output_end|>500. After the second week, he will be charged $500 * 2 = $<|python_start|>500*2<|python_end|><|output_start|>1000<|output_end|>1000. In total, George will have to pay $500 + $1000 = $<|python_start|>500+1000<|python_end|><|output_start|>1500<|output_end|>1500 in fees. #### 1500`

## wrong reasoning (other) (8187 samples, 8.5%)

- step 136, problem 2188, ref **50**, pred **141**
  - Q: A car manufacturing company that produces 100 cars per month wants to increase its production to reach 1800 cars per year. How many cars should the company add to the monthly production rate to reach that target?
  - A: `The target car production is 1800 cars per year. The car manufacturing company wants to increase its production to 1800 - 100 = <|python_start|>1800-100<|python_end|><|output_start|>1700<|output_end|>1700 cars per month. So, the company should add 1700/12 = <|python_start|>1700/12<|python_end|><|output_start|>141.66666666666666<|output_end|>141.666666666666667 cars per month to its current monthly production rate. #### 141`

- step 124, problem 1994, ref **16**, pred **48**
  - Q: Oliver has 4 friends that he is inviting to a party at the arcade. Game tokens cost 30 for $1. Each game costs 2 tokens. If he wants all his friends to get to play 60 games each, how much will it cost?
  - A: `Each friend gets 60 games, so Oliver needs 4*60=$<|python_start|>4*60<|python_end|><|output_start|>240<|output_end|>240 worth of tokens. The cost of the tokens is 240*2=$<|python_start|>240*2<|python_end|><|output_start|>480<|output_end|>480. #### 48`

- step 185, problem 2968, ref **26**, pred **9**
  - Q: Mitzel spent 35% of her allowance. If she spent $14, how much money is left in her allowance?
  - A: `There are a total of $14 x 35/100 = $<|python_start|>14*35/100<|python_end|><|output_start|>4.9<|output_end|>4.9 left. So, $14 - $4.9 = <|python_start|>14-4.9<|python_end|><|output_start|>9.1<|output_end|>9.1 is left. #### 9`

## wrong setup (right arithmetic on the wrong expression) (40359 samples, 41.9%)

- step 11, problem 180, ref **30**, pred **38**
  - Q: Marianne was 20 years old when Bella was 8 years old. How old will Marianne be when Bella turns 18?
  - A: `Since Bella was 8 years old when Marianne was 20, that means she was 20 - 8 = <|python_start|>20-8<|python_end|><|output_start|>12<|output_end|>12 years old when Marianne was 8 years old. So, Marianne is 20 + 12 = <|python_start|>20+12<|python_end|><|output_start|>32<|output_end|>32 years old now. Bella turns 18 in 18 - 12 = <|python_start|>18-12<|python_end|><|output_start|>6<|output_end|>6 years. So, Marianne will be 32 + 6 = <|python_start|>32+6<|python_end|><|output_start|>38<|output_end|>38 years old when Bella turns 18. #### 38`

- step 304, problem 4874, ref **45**, pred **55**
  - Q: Ginger owns a flower shop, where she sells roses, lilacs, and gardenias. On Tuesday, she sold three times more roses than lilacs, and half as many gardenias as lilacs.  If she sold 10 lilacs, what is the total number of flowers sold on Tuesday?
  - A: `With 10 lilacs sold three times more roses than lilacs, there were 10 lilacs * 3 = <|python_start|>10*3<|python_end|><|output_start|>30<|output_end|>30 roses. Half as many gardenias as lilacs is 30/2= <|python_start|>30/2<|python_end|><|output_start|>15.0<|output_end|>15.0 gardenias. Adding up the number of roses, lilacs, and gardenias sold, there were 10 + 30 + 15 = <|python_start|>10+30+15<|python_end|><|output_start|>55<|output_end|>55 flowers sold. #### 55`

- step 261, problem 4188, ref **54**, pred **13**
  - Q: A box has 2 dozen water bottles and half a dozen more apple bottles than water bottles. How many bottles are in the box?
  - A: `There are 2 x 12 = <|python_start|>2*12<|python_end|><|output_start|>24<|output_end|>24 water bottles. There are 24/2 = <|python_start|>24/2<|python_end|><|output_start|>12.0<|output_end|>12.0 apple bottles. A box contains 12 + 1 = <|python_start|>12+1<|python_end|><|output_start|>13<|output_end|>13 bottles. #### 13`
