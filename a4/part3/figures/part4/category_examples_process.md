# process: 3 random wrong samples per error category

Rules are checked in the order of `error_category`; the first match wins.

## arithmetic error (wrong sum in text, not calculator) (3918 samples, 4.2%)

- step 191, problem 3060, ref **120**, pred **15**
  - Q: Every hour Joanne has to collect the coins out of the fountain inside the mall. During the first hour, she collected 15 coins. For the next two hours, she collected 35 coins from the fountain. In the fourth hour, she collected 50 coins from the fountain but she gave 15 of them to her coworker so she could buy a soda. How many coins did she have after the fourth hour?
  - A: `15+35=<|python_start|>15+35<|python_end|><|output_start|>50<|output_end|>50 coins 50-15=<|python_start|>50-15<|python_end|><|output_start|>35<|output_end|>35 coins The fourth hour had 4*35=<|python_start|>4*35<|python_end|><|output_start|>140<|output_end|>140 coins. After giving some away, she had 35-50=<|python_start|>35-50<|python_end|><|output_start|>-15<|output_end|>15 coins. #### 15`

- step 37, problem 599, ref **95**, pred **1500**
  - Q: If the first skyscraper was built 100 years ago, how many years in the future will it be 5 years before its 200th anniversary of being built?
  - A: `The first skyscraper was built 100 years ago, so in 200 years it will be 200 years = 100 + 100 = <|python_start|>200+100<|python_end|><|output_start|>300<|output_end|>300 years old. In 400 years, it will be 400 years = 300 + 400 = <|python_start|>400+300<|python_end|><|output_start|>700<|output_end|>700 years old. In 800 years, it will be 800 years = 700 + 800 = <|python_start|>800+700<|python_end|><|output_start|>1500<|output_end|>1500 years old. #### 1500`

- step 327, problem 5232, ref **90**, pred **4**
  - Q: Jake trips over his dog 40% percent of mornings. 25% of the time he trips, he drops his coffee. What percentage of mornings does he NOT drop his coffee?
  - A: `First find the number of times Jake trips: 40% * 40/100 = <|python_start|>40*.01*40<|python_end|><|output_start|>16.0<|output_end|>16.0 Then subtract the number of times he drops coffee: 16% * 25/100 = <|python_start|>16*.01*25/100<|python_end|><|output_start|>0.04<|output_end|>0.04 #### 4`

## close (within 10%) (2328 samples, 2.5%)

- step 450, problem 7214, ref **554**, pred **600**
  - Q: June's mom promises to pay her 1 cent for every cloverleaf she picks from the lawn. June picks 200 clovers in total. 75% have 3 petals. 24% have two petals and 1% have four petals. How many cents does June earn?
  - A: `There are 150 clovers with 3 leaves because 200 times .75 equals <|python_start|>200*.75<|python_end|><|output_start|>150.0<|output_end|>150.0. There are 48 clovers with 2 leaves because 200 times .24 equals <|python_start|>200*.24<|python_end|><|output_start|>48.0<|output_end|>48.0. There are 2 clovers with four leaves because 200 times .01 equals <|python_start|>200*.01<|python_end|><|output_start|>2.0<|output_end|>2.0. The four-leaf clovers are worth 4 times 150, which is <|python_start|>4*150<|python_end|><|output_start|>600<|output_end|>600 cents. #### 600`

- step 287, problem 4599, ref **55**, pred **50**
  - Q: Beyonce releases 5 different singles on iTunes. Then she releases 2 albums that each has 15 songs and 1 album that has 20 songs. How many songs has Beyonce released in total?
  - A: `In her 2 albums, Beyonce releases 2 x 15 = <|python_start|>2*15<|python_end|><|output_start|>30<|output_end|>30 songs. In her 1 album, Beyonce releases 1 x 20 = <|python_start|>1*20<|python_end|><|output_start|>20<|output_end|>20 songs. So, her total number of songs is 30 + 20 = <|python_start|>30+20<|python_end|><|output_start|>50<|output_end|>50 songs. #### 50`

- step 57, problem 925, ref **48**, pred **52**
  - Q: A bird is building a nest from twigs. The bird has put twelve twigs together already to make a circle. For each twig it placed into the circle, it wants to weave in six more twigs to fill out the nest. It knows a tree that has dropped a third of the twigs it needs. How many twigs will the bird still need to find to finish its nest?
  - A: `The bird has already put twelve twigs together so that forms twelve * 6 = <|python_start|>12*6<|python_end|><|output_start|>72<|output_end|>72 twigs. For those twigs, the bird wants to weave in six more so 72 + 6 = <|python_start|>72+6<|python_end|><|output_start|>78<|output_end|>78 twigs. It knows a tree that has dropped a third of the twigs it needs which dropped 78 / 3 = <|python_start|>78/3<|python_end|><|output_start|>26.0<|output_end|>26.0 twigs. So the bird still needs to find 78 - 26 = <|python_start|>78-26<|python_end|><|output_start|>52<|output_end|>52 more twigs to finish its nest. #### 52`

## copied a number from the question (3821 samples, 4.1%)

- step 282, problem 4512, ref **80**, pred **60**
  - Q: In a triangle with angles A, B, and C, A is 60 degrees, and B is two times as big as C. Calculate the angle of B.
  - A: `If A is 60 degrees, then B is two times A = 2A = 2*60 =<|python_start|>2*60<|python_end|><|output_start|>120<|output_end|>120 degrees. In a triangle, the sum of the angles is 180 degrees, so angle B is 180-120 =<|python_start|>180-120<|python_end|><|output_start|>60<|output_end|>60 degrees. #### 60`

- step 217, problem 3479, ref **54**, pred **4**
  - Q: At the zoo, there are 5 different types of animals. Seeing each animal type takes around 6 minutes. How much time would it take to see each animal type if the zoo decided to import 4 new species?
  - A: `If the zoo decided to import 4 new species, the total time it would take to see all of the animal types would increase by 4 * 6 = <|python_start|>4*6<|python_end|><|output_start|>24<|output_end|>24 minutes. So, the total time it would take for the zoo to see each animal type if they decided to import 4 new species would increase by 24 / 5 = <|python_start|>24/5<|python_end|><|output_start|>4.8<|output_end|>4.8 minutes per animal type. #### 4`

- step 47, problem 752, ref **8**, pred **56**
  - Q: Two runners are competing in a 10-mile race.  The first runs at an average pace of 8 minutes per mile, while the second runs at an average pace of 7 minutes per mile.  After 56 minutes, the second runner stops for a drink of water.  For how many minutes could the second runner remain stopped before the first runner catches up with him?
  - A: `After 56 minutes, the second runner has traveled 56/7 = <|python_start|>56/7<|python_end|><|output_start|>8.0<|output_end|>8.0 miles. When the second runner stops for a drink of water, he travels a total of 8.0 - 7 = <|python_start|>8-7<|python_end|><|output_start|>1<|output_end|>1 mile. Therefore, the second runner can stop for 1 x 56 = <|python_start|>56*1<|python_end|><|output_start|>56<|output_end|>56 minutes before the first runner catches up. #### 56`

## format mismatch (numerically equal) (7 samples, 0.0%)

- step 41, problem 659, ref **125**, pred **0125**
  - Q: For every 100 additional people that board a spaceship, its speed is halved. If the speed of the spaceship with 200 people on board is 500km per hour, what is its speed in km/hr when there are 400 people on board?
  - A: `For 200 people the ship speed is 500 km/hr / 100 people = <|python_start|>500/100<|python_end|><|output_start|>5.0<|output_end|>5.0 km/hr With 400 people the ship speed is 5.0 km/hr / 400 people = <|python_start|>5.0/400<|python_end|><|output_start|>0.0125<|output_end|>0.0125 km/hr #### 0125`

- step 2, problem 33, ref **6**, pred **6.0**
  - Q: Monica and Michelle are combining their money to throw a party. Monica brings $15. Michelle brings $12. The cake costs 15 dollars, and soda is $3 a bottle. Each bottle of soda has 12 servings and they buy as many bottles of soda as they can afford. If there are 8 total guests, how many servings of soda does each get?
  - A: `The cake costs $15, so they need to buy 15 - 15 = $<|python_start|>15-15<|python_end|><|output_start|>0<|output_end|>0 of the soda. They bought 12 bottles of soda in total: 15 bottles / 12 servings = 1 bottle per guest. They can buy 1 bottle of soda per guest who has 12 servings, which means that each guest has 12 servings / 1 bottle = 12 servings per guest. They have 8 guests, so they have 8 * 12 = <|python_start|>8*12<|python_end|><|output_start|>96<|output_end|>96 servings of soda to buy. Each guest has 12 servings, so they have 0.5 * 12 = <|python_start|>0.5*12<|python_end|><|output_start|>6.0<|output_end|>6.0 servings of soda. #### 6.0`

- step 2, problem 44, ref **5**, pred **5.0**
  - Q: A desert garden’s sprinkler system runs twice a day during the cool morning and evening hours. It waters the garden with four liters of water in the morning and six liters in the evening. How many days does it take the sprinkler system to use 50 liters of water?
  - A: `Every day, the sprinkler system uses 4 + 6 = <|python_start|>4+6<|python_end|><|output_start|>10<|output_end|>10 liters of water. Thus, it takes the sprinkler system 50 / 10 = <|python_start|>50/10<|python_end|><|output_start|>5.0<|output_end|>5.0 days to use 50 liters of water. #### 5.0`

## no #### (finished text without an answer line) (920 samples, 1.0%)

- step 4, problem 69, ref **25**, pred **nan**
  - Q: A jar contains 9 blue pens, 21 black pens, and 6 red pens. Four blue pens are removed and then seven black pens are removed. How many pens are left in the jar?
  - A: `To find the total number of pens left in the jar, let's start by understanding the initial problem. We know that the jar contains 9 blue pens, 21 black pens, and 6 red pens. We've also been given that four of the 9 blue pens were removed, leaving 29 pens in the jar to be filled with pens.  At this point, we are faced with a situation where we must subtract the number of pens that were removed from the initial total count of pens. This is because we know we can't add pens to the jar, as that would result in a total of 0 pens. A 29-pack of pens is a standard number of pencils.   So, by subtracting the 29 pens that were removed from the total pencils of 90 (the 9 + 21 + 6 = 90 pens in a pencil), we are left with 94 pens to be filled.`

- step 2, problem 35, ref **14**, pred **nan**
  - Q: Mara has 40 crayons and 10 percent of her crayons are pink. Luna has 50 crayons and 20 percent of them are pink. In total how many pink crayons do Mara and Luna have?
  - A: `To find out how many pink crayons each person has, we need to calculate 10 percent of their total number of crayons. Mara has 40 crayons out of a total of 10 percent, so 10/100 * 40 = 40 pink crayons. Luna has 50 crayons out of a total of 10 percent, so 10/100 * 50 = 50 pink crayons. Adding these together, Mara has 40 + 50 = 70 pink crayons. And Luna has 50 + 20 = 60 pink crayons.   10 percent equals 40 pink crayons. And in each case, we add the respective fractions: Mara has 40 + 70 = 110 pink crayons. Since there are two of each color, Mara's total number of pink crayons is 110 * 2 = 220. And Luna's total number of pink crayons is 40 + 50 = 70, so her total number of pink crayons is 70 + 60 = 190.`

- step 4, problem 69, ref **25**, pred **nan**
  - Q: A jar contains 9 blue pens, 21 black pens, and 6 red pens. Four blue pens are removed and then seven black pens are removed. How many pens are left in the jar?
  - A: `To find out how many pens are left in the jar, let's start by fixing the number of blue pens and the number of black pens we don't want to remove.   We have 9 blue pens and 6 black pens in the jar, so there are 6 - 9 = 1 blue pen left, plus 7 black pens removed.   The remaining number of pens in the jar is given by the number of pens removed - which equals 1 plus 7, but since the question asks for the number of pens, the correct approach is to add the number of each type of pen, and then add back the 4 blue pens for a total of 9 + 6 - 4 = 16 pens.  Since there are 9 blue pens in the jar in the correct order, there are 9 - 16 - 4 = 3 pens left in the jar, but we are subtracting the blue pens from the total, and there were 9 from the total that are a part of the jar initially so the number left after removing 4 black pens is 9 - 4 = 4. Therefore, there are 3 pens left in the jar after the 4 black pens were removed.`

## no #### (stopped at a calculator call/result) (5249 samples, 5.6%)

- step 451, problem 7222, ref **8**, pred **nan**
  - Q: Maria is chopping up vegetables for a stew. She wants to cut up six times as many carrots as potatoes, twice as many onions as carrots, and 1/3 as many green beans as onions. If she has two potatoes, how many green beans does she need to cut?
  - A: `First, find the number of onions Maria needs: 6 * 2 = <|python_start|>6*2<|python_end|><|output_start|>12<|output_end|>12 onions. Then find the number of carrots Maria needs: 6 * 3 = <|python_start|>6*3<|python_end|><|output_start|>18<|output_end|>18 carrots. Then find the number of green beans Maria needs: 2 potatoes * 1/3 = <|python_start|>2*1/3<|python_end|><|output_start|>0.6666666666666666<|output_end|>0.`

- step 347, problem 5554, ref **20**, pred **nan**
  - Q: Barbara Blackburn can type 212 words per minute.  Due to Carpal tunnel syndrome, Barbara cannot use her left hand for a while so her typing speed is now 40 words less per minute. If she is supposed to type a document with 3440 words, how many minutes will it take her to finish typing the document?
  - A: `Due to carpal tunnel syndrome, Barbara's typing speed is reduced to 40 words per minute * 212 = <|python_start|>40*212<|python_end|><|output_start|>8480<|output_end|>8480 words per minute. So she can finish the document in 8480 / 3440 = <|python_start|>8480/3440<|python_end|><|output_start|>2.4651162790697674<|output_end|>2.46`

- step 39, problem 636, ref **1**, pred **nan**
  - Q: When Michelle makes fresh pasta, she first makes the dough, then she rolls it out and cuts it, and then she hangs it on racks to dry for cooking later. She needs a drying rack for each three pounds of pasta she makes, and it takes two cups of flour to make each pound of pasta dough. She owns three racks right now. How many more drying racks will Michelle need if she makes pasta using three 8-cup bags of flour?
  - A: `Michelle used 3 * 8 = <|python_start|>3*8<|python_end|><|output_start|>24<|output_end|>24 cups of flour for three pounds of pasta dough. She made 24 / 2 = <|python_start|>24/2<|python_end|><|output_start|>12.0<|output_end|>12.0 pounds of pasta dough. She needs drying racks for 12 * 3 = <|python_start|>12*3<|python_end|><|output_start|>36<|output_end|>36 drying racks. Thus, Michelle needs 36 - <|python_start|>36-<|python_start|>36-<|python_end|><|python_end|><|python_end|><|python_end|><|python_start|>36-<|python_start|>36-<|python_end|><|python_end|><|python_start|><|python_start|>`

## no #### (stopped mid-sentence) (17592 samples, 18.8%)

- step 231, problem 3707, ref **4**, pred **nan**
  - Q: The Indigo Restaurant receives 18 online customer reviews. They receive six 5-star reviews, seven 4-star reviews, four 3-star reviews, and one 2-star review. What is the average star rating for Indigo Restaurant based on these reviews?
  - A: `Total stars for 6 5 star reviews is 6 x 5 = <|python_start|>6*5<|python_end|><|output_start|>30<|output_end|>30 stars. Total stars for 7 4 star reviews is 7 x `

- step 225, problem 3613, ref **15**, pred **nan**
  - Q: While reading in bed with his wife Susan, Charlie heard a noise at the door. It was Sarah entering the bedroom with 4 friends. If there were also 8 people in the living room, how many people are in the house?
  - A: `Sarah and her 4 friends have a total of 4+1=<|python_start|>4+1<|python_end|><|output_start|>5<|output_end|>5 people. Together with Charlie, there are 5+Sarah=<|python_start|>5+Sarah<|python_end|><|python_end|>`

- step 353, problem 5661, ref **4**, pred **nan**
  - Q: Tom needs to lower a rope down 6 stories.   One story is 10 feet.  The only rope being sold is 20 feet long but you lose 25% when lashing them together.  How many pieces of rope will he need to buy?
  - A: `He has 10*6 =<|python_start|>10*6<|python_end|><|output_start|>60<|output_end|>60 feet He loses 20*.25 =<|python_start|>20*.25<|python_end|><|output_start|>5.0<|output_end|>5.0 when lashing them together He gets 60-5 =<|python_start|>60-5<|python_end|><|output_start|>55<|output_end|>55 feet So he needs to buy 55/`

## no calculator use (wrong reasoning) (361 samples, 0.4%)

- step 426, problem 6829, ref **8**, pred **2**
  - Q: Delta, Beta and Gamma decided to share 40 donuts. Delta took 8 donuts and Beta took three times as many as Gamma. How many donuts did Gamma receive?
  - A: `Let x be the number of donuts that Gamma has. The total number of donuts that Delta and Beta have is 8 + 3x = 8 + 3x. Combining like terms, we get 4x = 8. Dividing both sides by 4, we get x = 8 / 4 = 2. Therefore, Gamma has x = 2 donuts. #### 2 The answer is: 2`

- step 360, problem 5762, ref **3000**, pred **60**
  - Q: Tobias went to a swimming pool for 3 hours. Swimming every 100 meters took him 5 minutes, but every 25 minutes he had to take a 5-minute pause. How many meters did Tobias swim during his visit to the swimming pool?
  - A: `Tobias was able to swim for 5 minutes, which took him [5 minutes / 100] meters, so he got [5/100] meters. He had to take a 5-minute pause, which took him [5/100] minutes, so he got [5/100] * 60 seconds, which is equal to [60/100] meters. Therefore, Tobias was able to swim for [60/100] meters. #### 60`

- step 163, problem 2612, ref **40**, pred **25**
  - Q: Everett built a rectangular concrete patio that was four times as long as it was wide.  If the perimeter of the patio was 100 feet, what was the length of the patio, in feet?
  - A: `Let "x" be the length of the patio in feet. Then, the length of the patio is 4*x. The perimeter of the patio is 100, so we have:  100 = 4*x + x. Combine like terms and we get:  100 = 4x. Dividing both sides by 4 gives us: x = 100 / 4 = 25. So, the length of the patio is 25 feet. #### 25`

## sign error (18 samples, 0.0%)

- step 24, problem 392, ref **15**, pred **-15**
  - Q: Grover bought 3 boxes of face masks. He plans to sell them for $0.50 each. If each box has 20 face masks, and he bought the 3 boxes for $15, how much will be his total profit?
  - A: `Grover bought 3 boxes for $15, so he spent $15 x 3 = $<|python_start|>15*3<|python_end|><|output_start|>45<|output_end|>45 on the face masks. He bought each box for $20, so he spent $20 x 3 = $<|python_start|>20*3<|python_end|><|output_start|>60<|output_end|>60 on the face masks. Thus, his total profit is $45 - $60 = $<|python_start|>45-60<|python_end|><|output_start|>-15<|output_end|>-15. #### -15`

- step 27, problem 437, ref **5**, pred **-5**
  - Q: If Tony normally has a temperature of 95 degrees, and he comes down with a sickness that raises his temperature by 10 degrees, how many degrees above the threshold of fever is his temperature if a fever is anything over 100 degrees?
  - A: `First find the threshold for a fever by multiplying 10 by 10, converting to a more standard temperature scale: 10 * 10 = <|python_start|>10*10<|python_end|><|output_start|>100<|output_end|>100 degrees Then subtract that number from the normal temperature to find the answer in normal scale: 95 - 100 =<|python_start|>95-100<|python_end|><|output_start|>-5<|output_end|>-5 degrees #### -5`

- step 17, problem 286, ref **9**, pred **-9**
  - Q: Christine figures it would take a pint of paint to paint the front and back of 1 door in her house.  She has 8 doors to paint.  At the paint store, she can either buy 8 separate pints of paint for $8.00 a pint or a gallon of paint (which is the same as 8 pints) for a flat $55.00  How much money will she save if she buys the gallon of paint instead of 8 pints?
  - A: `8 pints of paint cost $8.00 each so they would cost her 8*8 = $<|python_start|>8*8<|python_end|><|output_start|>64<|output_end|>64 8 pints of paint cost $64 in total, or a gallon of paint cost $55.00. So if she buys the gallon, shell save 55-64 = $<|python_start|>55-64<|python_end|><|output_start|>-9<|output_end|>-9 #### -9`

## stopped at an intermediate step (9716 samples, 10.4%)

- step 32, problem 513, ref **26**, pred **6**
  - Q: A liter of chlorine costs $10 and is now sold at 20% off. A box of soap that costs $16 is now sold at 25% off. How much will you save if you buy 3 liters of chlorine and 5 boxes of soap?
  - A: `For 3 liters of chlorine, I can save $10 x 20/100 = $<|python_start|>10*20/100<|python_end|><|output_start|>2.0<|output_end|>2.0. For 5 boxes of soap, I can save $16 x 25/100 = $<|python_start|>16*25/100<|python_end|><|output_start|>4.0<|output_end|>4.0. So the cost savings of me buying 3 liters of chlorine and 5 boxes of soap is $2.0 + $4.0 = $<|python_start|>2+4<|python_end|><|output_start|>6<|output_end|>6. #### 6`

- step 384, problem 6146, ref **3**, pred **6**
  - Q: Jeanine bought 18 pencils and Clare bought half as many pencils. If Jeanine gave one third of his pencils to Abby, how many more pencils than Clare does Jeanine have now?
  - A: `Clare bought 18/2=<|python_start|>18/2<|python_end|><|output_start|>9.0<|output_end|>9.0 pencils. Jeanine gave out 1/3*9=<|python_start|>1/3*9<|python_end|><|output_start|>3.0<|output_end|>3.0 pencils. Jeanine has 9-3=<|python_start|>9-3<|python_end|><|output_start|>6<|output_end|>6 more. #### 6`

- step 53, problem 852, ref **6**, pred **5**
  - Q: James bought a gallon of milk for $3, a bunch of bananas for $2, and paid 20% sales tax. How much money did James spend?
  - A: `James spent a total of $3 + $2 + $20 = $<|python_start|>3+2+20<|python_end|><|output_start|>25<|output_end|>25. So, James spent $25 x 20/100 = $<|python_start|>25*20/100<|python_end|><|output_start|>5.0<|output_end|>5.0. #### 5`

## truncated (ran out of tokens) (449 samples, 0.5%)

- step 2, problem 45, ref **140**, pred **nan**
  - Q: Mr. Langsley commutes to work every day by bus. The bus picks him up at 6:00 a.m. and takes forty minutes to arrive at the first station. If Mr. Langsley arrives at work at 9:00 a.m., what's the total time taken in minutes from the first station to Mr. Langsley's workplace?
  - A: `Let's break down the problem by analyzing the given information and relationships between the time it takes to arrive at each station and the time taken to reach Mr. Langsley's workplace.  We know that the bus picks Mr. Langsley up at 6:00 a.m., taking a total of 40 minutes to arrive at the first station. This implies that it takes 40 minutes for the bus to reach Mr. Langsley's workplace.  After arrival at the first station, Mr. Langsley takes 6:00 a.m. and gets there in 40 minutes. Since it takes 9:00 a.m. to arrive at the second station, the overall total time is 9:00 a.m. + 40 minutes = 9:40 minutes, which is equal to 2:20 minutes.  However, we need to account for the 40 minutes it takes to arrive at the first station and the total time it takes to reach Mr. Langsley's workplace, which is 2:20 minutes. Therefore, the total time taken from the first station to Mr. Langsley's workplace is 2:20 + 40 minutes = 2:50 minutes.  So, the total time taken up by Mr`

- step 65, problem 1052, ref **148**, pred **nan**
  - Q: A bird watcher records the number of birds he sees each day.  One Monday he sees 70 birds.  On Tuesday he sees half as many birds as he did on Monday.  On Wednesday he sees 8 more birds than he did on Tuesday.  How many total birds did the bird watcher see from Monday to Wednesday?
  - A: `Monday:70 Tuesday:70/2 Wednesday:8 more birds than Tuesday = 8+(70-70)/2 Wednesday:8+(70-70)/2 Wednesday:8+(70+70)/2 Wednesday:8+(350)/2 Wednesday:8+(350)/2 Wednesday:8+350/2 Wednesday:8+350/2 Wednesday:8+350/2 Wednesday:8+350 Thursday:70 Thursday:70/2 Thursday:70+(70-70)/2 Thursday:70+(70+35)/2 Thursday:70+(350)/2 Thursday:70+350/2 Thursday:70+350 Thursday:70+350 Thursday:70+350 Thursday:70+350 Thursday:70+350 Thursday:70+350 Thursday:70+350 Thursday:70+350 Thursday:70+350 Thursday:70+350 Thursday:70+350 Thursday:70+350 Thursday:70+350  Total birds: 70+350+35`

- step 15, problem 243, ref **16**, pred **nan**
  - Q: Hadassah took six hours to paint 12 paintings. What would be the total time she's taken to finish all the paintings if she paints 20 more paintings?
  - A: `If the hanassah wants to know the total time she's taken to paint 12 paintings, we should use the formula: time = total painting / number of paintings. Substituting hanassah's time, we get: total painting / hanassah's painting. Multiplying 12 by 6, we get: 12 * 6 = 48 / 6. Multiplying 48 by 20, we get: 48 * 20 = 960 / 20. Multiplying 960 by 60, we get: 960 * 60 = 21600 / 60. Multiplying 21600 by 24, we get: 21600 * 24 = 3160000 / 24. Multiplying 3160000 by 16, we get: 3160000 * 16 = 1920000 / 16. Multiplying 1920000 by 15, we get: 1920000 * 15 = 2205000 / 15. Therefore, the total time Hadassah's paints will be 3160000 / 20 = 15`

## unit/scale error (x10, x100, x60...) (1330 samples, 1.4%)

- step 378, problem 6055, ref **34**, pred **2040**
  - Q: Dustin and Sam are both reading. Dustin can read 75 pages in an hour. Sam can read 24 pages in an hour. How many more pages does Dustin read in 40 minutes compared to Sam?
  - A: `Dustin reads a total of 75 pages/hour x 40 minutes = <|python_start|>75*40<|python_end|><|output_start|>3000<|output_end|>3000 pages. Sam reads a total of 24 pages/hour x 40 minutes = <|python_start|>24*40<|python_end|><|output_start|>960<|output_end|>960 pages. Dustin reads 3000 - 960 = <|python_start|>3000-960<|python_end|><|output_start|>2040<|output_end|>2040 pages more. #### 2040`

- step 154, problem 2473, ref **40**, pred **4**
  - Q: A man loves to go hiking.  He knows that he has to pack about .5 pounds of supplies for every mile he hikes.  He plans to go for a very long hike.  He knows that he can get 1 resupply during the hike that will be 25% as large as his first pack.  He can hike at a rate of 2.5 mph.  He is going to hike 8 hours a day for 5 days.  How much does he need to bring with his first pack?
  - A: `He is going to need 2*.5=<|python_start|>2*.5<|python_end|><|output_start|>1.0<|output_end|>1.0 pounds of supplies for every miles he hikes So, that means he needs 8*1=<|python_start|>8*1<|python_end|><|output_start|>8<|output_end|>8 pounds of supplies for the hike So, his first pack needs to have 8*.5=<|python_start|>8*.5<|python_end|><|output_start|>4.0<|output_end|>4.0 pounds of supplies #### 4`

- step 179, problem 2873, ref **480**, pred **4800**
  - Q: Jack is trying to stack cans in his emergency bunker. If he can fit 12 cans in one row, 4 rows on one shelf, and 10 shelves in one closet, how many cans can he store in each closet?
  - A: `First find the total number of cans Jack can stack: 12 cans/row * 4 rows/shelf * 10 shelves = <|python_start|>12*4*10<|python_end|><|output_start|>480<|output_end|>480 cans. Then find the total number of cans he can fit: 480 cans/container * 10 shelves = <|python_start|>480*10<|python_end|><|output_start|>4800<|output_end|>4800 cans. #### 4800`

## wrong reasoning (other) (7115 samples, 7.6%)

- step 443, problem 7090, ref **4000**, pred **2000**
  - Q: The cash price of a refrigerator was $8000. Samantha wanted to buy the refrigerator but pay in installments. If she paid a deposit of $3000 and paid 30 equal monthly installments of $300 each, calculate how much money she would have saved by paying cash.
  - A: `The total monthly installments of $300 would be 300*12=<|python_start|>300*12<|python_end|><|output_start|>3600<|output_end|>3600 installments If she paid a deposit of $3000, she would have paid a total of $3000+$3000= $<|python_start|>3000+3000<|python_end|><|output_start|>6000<|output_end|>6000 for the entire purchase after paying the deposit. When she paid $8000 for the refrigerator, she would have saved $6000-8000=$<|python_start|>6000-8000<|python_end|><|output_start|>-2000<|output_end|>2000 on the purchase #### 2000`

- step 271, problem 4348, ref **160**, pred **34**
  - Q: John's neighbor tells him to walk his dog for 1 hour each day for a total of $10. He does this for April, save for the 4 Sundays in April. He later spent $50 on books and gave his sister Kaylee the same amount. How much money did John have left?
  - A: `April has 30 days, so if he didn't walk his dog on Sundays, he worked for a total of 30 days - 4 days = <|python_start|>30-4<|python_end|><|output_start|>26<|output_end|>26 days. For the books he gave his sister $10, so he was left with 26 days - 10 books = <|python_start|>26-10<|python_end|><|output_start|>16<|output_end|>16 days. After buying some more books, he was left with 16 days - 50 books = <|python_start|>16-50<|python_end|><|output_start|>-34<|output_end|>34 days. #### 34`

- step 71, problem 1141, ref **76**, pred **12**
  - Q: There are 64 seventh graders at a middle school. This is 32% of the students at the school. The sixth graders comprise 38% of the students. How many sixth graders attend middle school?
  - A: `There are 64 / 7 = <|python_start|>64/7<|python_end|><|output_start|>9.142857142857142<|output_end|>9.142857142857142. So 9.142857142857142 = 9. And there are 38 / 3 = <|python_start|>38/3<|python_end|><|output_start|>12.666666666666666<|output_end|>12.6666666666666. So there are 12 sixth graders. #### 12`

## wrong setup (right arithmetic on the wrong expression) (40876 samples, 43.6%)

- step 411, problem 6591, ref **108**, pred **18**
  - Q: Shelly makes braided keychains for her friends at school. Each keychain takes 12 inches of thread to braid. This year, she made six friends in classes and half that number from after-school clubs. She wants to make each of them a keychain. How many inches of thread does Shelly need?
  - A: `Shelly made 6 friends in 6 classes, so she made a total of 6 friends * 6 classes = <|python_start|>6*6<|python_end|><|output_start|>36<|output_end|>36 inches of thread. She also made half the number of friends from after-school clubs, which means she made 36 / 2 = <|python_start|>36/2<|python_end|><|output_start|>18.0<|output_end|>18.0 inches of thread. #### 18`

- step 44, problem 719, ref **4**, pred **8**
  - Q: Brianna reads two books a month. This year, she was given six new books as a gift, she bought eight new books, and she plans to borrow two fewer new books than she bought from the library. How many of her old books from her old book collection will she have to reread to have two books to read a month this year?
  - A: `Brianna can read 2 * 6 = <|python_start|>2*6<|python_end|><|output_start|>12<|output_end|>12 books a year. She will have to read 12 - 8 = <|python_start|>12-8<|python_end|><|output_start|>4<|output_end|>4 books from her old collection. With two fewer books to borrow than she bought from the library, this year she will have to borrow 4 < 2 = <|python_start|>4-2<|python_end|><|output_start|>2<|output_end|>2 new books. Brianna will have to reread 4 * 2 = <|python_start|>4*2<|python_end|><|output_start|>8<|output_end|>8 of her old books. #### 8`

- step 276, problem 4429, ref **3**, pred **6**
  - Q: Frank has 7 one-dollar bills, 4 five-dollar bills, 2 ten-dollar bills, and 1 twenty-dollar bill. He goes to buy peanuts, which cost $3 a pound. He buys what he wants and has $4 in change. He plans to eat the peanuts all in one week. How many pounds does he eat on average per day?
  - A: `He has $7 in change because 4 times 5 equals <|python_start|>4*5<|python_end|><|output_start|>20<|output_end|>20. He has $3 in one five-dollar bill because 2 plus one five equals five. So he has $20 total because 7 plus 20 equals <|python_start|>7+20<|python_end|><|output_start|>27<|output_end|>27. He spent 7 times 3 equals <|python_start|>7*3<|python_end|><|output_start|>21<|output_end|>21. He spent 1 times 5 equals <|python_start|>1*5<|python_end|><|output_start|>5<|output_end|>5 on peanuts. He spent 21 total because 27 minus 21 equals <|python_start|>27-21<|python_end|><|output_start|>6<|output_end|>6 pounds a day on average. #### 6`
