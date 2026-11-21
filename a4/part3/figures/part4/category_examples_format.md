# format: 3 random wrong samples per error category

Rules are checked in the order of `error_category`; the first match wins.

## arithmetic error (wrong sum in text, not calculator) (5203 samples, 5.5%)

- step 465, problem 7441, ref **20**, pred **100**
  - Q: The length of a rectangle is four times its width. If the area is 100 m2. what is the length of the rectangle?
  - A: `The area of the rectangle is 4 * 100 m2 = <|python_start|>4*100<|python_end|><|output_start|>400<|output_end|>400 m2. The length of the rectangle is 400 m2 / 4 = <|python_start|>400/4<|python_end|><|output_start|>100.0<|output_end|>100.0 m. #### 100`

- step 319, problem 5119, ref **15**, pred **25**
  - Q: Tonya spent $90.00 on art supplies.  4 canvases cost $40.00 and a mixed set of paints cost 1/2 that much. She also spent $15.00 on an easel, and the rest of the money on paintbrushes. How much money did she spend on paintbrushes?
  - A: `The 4 canvases cost 40*4 = $<|python_start|>40*4<|python_end|><|output_start|>160<|output_end|>160. She spent 40+160 = $<|python_start|>40+160<|python_end|><|output_start|>200<|output_end|>200 for art supplies. The mixed set of paints is 1/2*200 = <|python_start|>1/2*200<|python_end|><|output_start|>100.0<|output_end|>100.0. She spent 15+100 = <|python_start|>15+100<|python_end|><|output_start|>115<|output_end|>115 for art supplies. She spent 90-115 = <|python_start|>90-115<|python_end|><|output_start|>-25<|output_end|>25 more dollars on an easel. #### 25`

- step 168, problem 2697, ref **50**, pred **29**
  - Q: Will and Henry go fishing in a river. Will catches 16 catfish and 10 eels. Henry challenges himself to catch 3 trout for every catfish Will catches. Due to environmental concerns, Henry decides to return half his catch after meeting his own challenge. How many fishes do they have altogether now?
  - A: `Will caught 16+10 = <|python_start|>16+10<|python_end|><|output_start|>26<|output_end|>26 fishes. Henry caught 3 trout each time Will caught 26 / 2 = <|python_start|>3<|python_end|><|output_start|>3<|output_end|>3 trout. They now have a total of 26 +3 = <|python_start|>26+3<|python_end|><|output_start|>29<|output_end|>29 fishes. #### 29`

## close (within 10%) (2451 samples, 2.6%)

- step 106, problem 1704, ref **72**, pred **66**
  - Q: Keegan is in school for 7.5 hours each day and he is taking 7 classes. He has history and chemistry classes for a combined total of 1.5 hours. How many minutes does Keegan spend in one of his other classes on average?
  - A: `He has 7 - 1.5 = <|python_start|>7-1.5<|python_end|><|output_start|>5.5<|output_end|>5.5 hours of other classes. So, he takes 5.5 / 5 = <|python_start|>5.5/5<|python_end|><|output_start|>1.1<|output_end|>1.1 hour per other class. Thus, he spends 1.1 x 60 = <|python_start|>1.1*60<|python_end|><|output_start|>66.0<|output_end|>66.0 minutes on average. #### 66`

- step 393, problem 6298, ref **170**, pred **180**
  - Q: Max fills up water balloons for 30 minutes at a rate of 2 water balloons every minute. Max’s friend Zach fills up water balloons for 40 minutes at a rate of 3 water balloons every minute. In the process, 10 of the water balloons pop on the ground. How many filled water balloons do Max and Zach have in total?
  - A: `Max fills up 30 minutes * 2 water balloons = <|python_start|>30*2<|python_end|><|output_start|>60<|output_end|>60 water balloons. Zach fills up 40 minutes * 3 water balloons = <|python_start|>40*3<|python_end|><|output_start|>120<|output_end|>120 water balloons. In total Max and Zach have 60 + 120 = <|python_start|>60+120<|python_end|><|output_start|>180<|output_end|>180 filled water balloons. #### 180`

- step 23, problem 372, ref **24**, pred **25**
  - Q: Dani has 3 cats; Binkie, Frankie and Spaatz.  Each cat has a collar decorated with gemstones.  Binkie has four times as many gemstones on his collar as does Frankie but Spaatz has two less than half as many gemstones on her collar as does Frankie.  If Spaatz has 1 Gemstone on her collar, how many gemstones does Binkie have on his collar?
  - A: `If Spaatz has 1 Gemstone on her collar, then half as many as Frankie is 1/2*3=<|python_start|>1/2*3<|python_end|><|output_start|>1.5<|output_end|>1.5 Gem. If Binkie has four times as many as Frankie (4+1=<|python_start|>4+1<|python_end|><|output_start|>5<|output_end|>5) then Binkie has 5*5=<|python_start|>5*5<|python_end|><|output_start|>25<|output_end|>25 gemstones on his collar. #### 25`

## copied a number from the question (4031 samples, 4.3%)

- step 370, problem 5930, ref **20**, pred **9**
  - Q: Sue borrowed 15 books and 6 movies. She returned 8 books. She then returned a third of the movies to the library and checked out 9 more books. How many movies and books does Sue now have?
  - A: `Sue has 15-8 = <|python_start|>15-8<|python_end|><|output_start|>7<|output_end|>7 books left. Sue returned 6/3 = <|python_start|>6/3<|python_end|><|output_start|>2.0<|output_end|>2.0 movies to the library. Sue has 7+2 = <|python_start|>7+2<|python_end|><|output_start|>9<|output_end|>9 books and movies combined. #### 9`

- step 266, problem 4266, ref **640**, pred **1**
  - Q: Since 1989, Lily has treated herself to 1 hydrangea plant, each year.  Each plant costs $20.00.  By 2021, how much money has Lily spent on hydrangeas?
  - A: `She wants to buy 1 plant in 1989 so in 1921 she will buy 1*20 = $<|python_start|>1*20<|python_end|><|output_start|>20<|output_end|>20. By 2021 she will have bought 20-19 = $<|python_start|>20-19<|python_end|><|output_start|>1<|output_end|>1 left. #### 1`

- step 260, problem 4173, ref **4**, pred **20**
  - Q: Hanna has twice as many erasers as Rachel.  Rachel has three less than one-half as many erasers as Tanya has red erasers.  If Tanya has 20 erasers, and half of them are red, how many erasers does Hanna have?
  - A: `Rachel has 20/2 = <|python_start|>20/2<|python_end|><|output_start|>10.0<|output_end|>10.0. Hanna has 10*2 = <|python_start|>10*2<|python_end|><|output_start|>20<|output_end|>20. #### 20`

## format mismatch (numerically equal) (3 samples, 0.0%)

- step 0, problem 15, ref **3**, pred **3.0**
  - Q: Niko has bought 9 pairs of socks that cost $2 each and plans to resell them. He wants to gain 25% profit from four of the pairs of socks and $0.2 profit each for the other 5 pairs of socks. How much will his total profit be?
  - A: `Niko will earn $2 x 25/100 = $<|python_start|>2*25/100<|python_end|><|output_start|>0.5<|output_end|>0.5 profit from each of the first four pairs of socks. So, his total profit will be $0.5 x 4 = $<|python_start|>0.5*4<|python_end|><|output_start|>2.0<|output_end|>2.0. His earnings for the four pairs of socks are $2 x 4 = $<|python_start|>2*4<|python_end|><|output_start|>8<|output_end|>8. His total earnings for the five pairs of socks is $0.2 x 5 = $<|python_start|>0.2*5<|python_end|><|output_start|>1.0<|output_end|>1.0. Thus, his total profit is $2.0 + $1.0 = $<|python_start|>2.0+1.0<|python_end|><|output_start|>3.0<|output_end|>3.0. #### 3.0`

- step 0, problem 10, ref **2**, pred **2.0**
  - Q: Trace has five shopping bags that weigh the same amount as Gordon’s two shopping bags. One of Gordon’s shopping bags weighs three pounds and the other weighs seven. Trace’s shopping bags all weigh the same amount. How many pounds does one of Trace’s bags weigh?
  - A: `Gordon’s bags weigh 3 + 7 = <|python_start|>3+7<|python_end|><|output_start|>10<|output_end|>10 pounds. Trace’s five bags all weigh the same amount so each bag weighs 10 / 5 = <|python_start|>10/5<|python_end|><|output_start|>2.0<|output_end|>2.0 pounds. #### 2.0`

- step 2, problem 44, ref **5**, pred **5.0**
  - Q: A desert garden’s sprinkler system runs twice a day during the cool morning and evening hours. It waters the garden with four liters of water in the morning and six liters in the evening. How many days does it take the sprinkler system to use 50 liters of water?
  - A: `Every day, the sprinkler uses 4 liters of water in the morning and 6 liters in the evening, so its daily usage is 4 + 6 = 10 liters. The sprinkler runs for 50 minutes, which is also equal to 50/10 = <|python_start|>50/10<|python_end|><|output_start|>5.0<|output_end|>5.0 hours. Thus, it takes 5.0 hours to use 50 liters of water at the sprinkler's daily rate. #### 5.0`

## no #### (finished text without an answer line) (687 samples, 0.7%)

- step 0, problem 4, ref **15**, pred **nan**
  - Q: Ezekiel hikes as a hobby. This past summer, he did a challenging three-day hike across 50 kilometers of wilderness. The first day, he covered 10 kilometers of steep mountainside. The second day was flatter and he was able to cover half the full hike distance. How many kilometers did he have to hike on the third day to finish the hike?
  - A: `To find out how many kilometers Ezekiel had to hike on the third day, we need to subtract the distance of the first day from the distance of the second day's hike.  The first day Ezekiel did was 10 kilometers, and since the second day was half the distance, it was 5 kilometers.  So, the distance of the first day is 10 - 5 = 5 kilometers.  On the second day, he hiked 50 kilometers.  To find out how much the distance of the second day is, we subtract its value from the distance of the first day: 10 - 5 = 5 kilometers.  Therefore, Ezekiel had to hike for a total of 5 kilometers to finish the hike on the third day.`

- step 1, problem 18, ref **22**, pred **nan**
  - Q: In the park, the first rose bush has 12 red flowers.  The second rose bush has 18 pink flowers.  The third rose bush has 20 yellow flowers.  The fourth rose bush has 8 orange flowers.  For her vase, Lorelei picks 50% of the red roses, 50% pink roses, 25% of the yellow roses, and 25% orange roses. How many roses are in her vase?
  - A: `To find the total number of roses in Lorelei's vase, we need to calculate the number of each type of rose and then multiply it by 1, the percentage in the vase. The number of red roses Lorelei picked is 50% of 12 red roses, which is 12 * 0.5 = 6 red roses. The number of pink roses, as calculated earlier, is 50% of 18 pink roses, which is 6 * 0.5 = 3 pink roses. The number of yellow roses, calculated earlier, is 25% of 20 yellow roses, which is 0.25 * 20 = 5 yellow roses. The number of orange roses, calculated earlier, is 25% of 8 orange roses, which is 0.25 * 8 = 4 orange roses. Now, we'll add up the total number of each type of rose in the vase to find the total number of roses Lorelei picked. 6 + 3 + 5 + 4 = 18 roses. Therefore, Lorelei's vase contains 18 roses.`

- step 4, problem 74, ref **11**, pred **nan**
  - Q: Michael saved 5 of his cookies to give Sarah, who saved a third of her 9 cupcakes to give to Michael. How many desserts does Sarah end up with?
  - A: `Michael saved 5 of his cookies for Sarah, who saved a third of her 9 cupcakes to give to Michael, for a total of 5 x 9 = 45 cookies saved for Michael. To find out how many desserts Sarah end up with, we need to subtract the number of cookies she saved from the total number of her 9 cupcakes.   This means 9 - 5 = 5 of her 9 cupcakes were saved for Michael by Michael's side, so she ends up with 5 x 9 = 45 desserts.`

## no #### (stopped at a calculator call/result) (1777 samples, 1.9%)

- step 37, problem 606, ref **21**, pred **nan**
  - Q: Tricia buys large bottles of iced coffee that have 6 servings per container.  She drinks half a container a day.  The coffee is currently on sale for $3.00 a bottle.  How much will it cost her to buy enough bottles to last for 2 weeks?
  - A: `She drinks half a container a day and there are 6 servings in 1 container so she drinks 6/6 = <|python_start|>6/`

- step 408, problem 6539, ref **55**, pred **nan**
  - Q: Ivy baked 20 cupcakes in the morning and fifteen more cupcakes in the afternoon than in the morning. How many cupcakes did she bake?
  - A: `In the afternoon, she baked 20 + 15 = <|python_start|>20+15<|python_end|><|output_start|>35<|output_end|>35 cupcakes. `

- step 395, problem 6323, ref **25**, pred **nan**
  - Q: At the Delicious Delhi restaurant, Hilary bought three samosas at $2 each and four orders of pakoras, at $3 each, and a mango lassi, for $2. She left a 25% tip. How much did the meal cost Hilary, with tax, in dollars?
  - A: `The samosas cost 3*2 = <|python_start|>3*2<|python_end|><|output_start|>6<|output_end|>6. The pakoras cost 4*3 = <|python_start|>4*3<|python_end|><|output_start|>12<|output_end|>12. The food`

## no #### (stopped mid-sentence) (14174 samples, 15.1%)

- step 178, problem 2850, ref **13**, pred **nan**
  - Q: Corna wants to buy a shirt. The store buys the shirt for $20, but charges 30% for profit. However, the shirt is on sale for 50% off the selling price. What is the price now?
  - A: `First find how much the store makes in profit: $20 * 0.30 = $<|python_start|>20*0.30<|python_end|><|output_start|>6.0<|output_end|>6.0. Then subtract the final price from the selling price from the buying price to find the price before the sale: $20`

- step 351, problem 5629, ref **110**, pred **nan**
  - Q: The pet store can buy a goldfish for $.25 and sell it for $.75. The owner plans to use the profits from goldfish sales to buy a new tank, which costs $100. After one week, he is 45% short of the price. How many goldfish did he sell that week?
  - A: `The goldfish costs $.25 each so .45* 100 = $<|python_start|>45*100<|python_end|><|output_start|>4500<|output_end|>4500. He is short $4500`

- step 466, problem 7468, ref **2**, pred **nan**
  - Q: The battery charge in Mary’s cordless vacuum cleaner lasts ten minutes. It takes her four minutes to vacuum each room in her house. Mary has three bedrooms, a kitchen, and a living room. How many times does Mary need to charge her vacuum cleaner to vacuum her whole house?
  - A: `Mary will take 4 * 3 = <|python_start|>4*3<|python_end|><|output_start|>12<|output_end|>12 minutes to vacuum her three bedrooms. Mary will take 12 / 2 = <|python_start|>12/2<|python_end|><|output_start|>6.0<|output_end|>6.0 minutes to vacuum her living room. Mary will need to charge her vacuum cleaner 6 * `

## no calculator use (wrong reasoning) (339 samples, 0.4%)

- step 323, problem 5176, ref **125**, pred **30**
  - Q: Jackson has 5 times more money than Williams. Together, they have $150. How much money, in dollars, does Jackson have?
  - A: `Let x be the amount Williams has. Jackson has 5*x dollars. We know Williams has 5*x+x = 150. Simplifying the equation, we get 5*x = 150. Dividing both sides by 5, we get x=30. #### 30`

- step 24, problem 387, ref **-12**, pred **-1.5**
  - Q: Four days' temperatures were recorded for Wayupnorth, Canada. The temperatures were: -36 degrees Fahrenheit, +13 degrees Fahrenheit, -15 degrees Fahrenheit, and -10 degrees Fahrenheit. What was the average number of degrees (Fahrenheit) in Wayupnorth, Canada on the 4 days recorded?
  - A: `To find the average number of degrees (Fahrenheit) in Wayupnorth, Canada, we need to add up the temperature readings and divide by the number of readings. The temperature readings are -36 + (-13 + -15 + (-10) = -18 degrees Fahrenheit. Adding up the readings: -18 + (-13 + -15 + (-10) = -33 degrees Fahrenheit. Dividing by the number of readings (4) gives the average temperature: -33/4 = -1.5 degrees Fahrenheit. #### -1.5`

- step 118, problem 1902, ref **4**, pred **0.5**
  - Q: Arlene hiked 24 miles on Saturday, carrying a 60-pound backpack. She is exactly 5 feet tall. She spent 6 hours hiking. The temperature during the day was 60 degrees Fahrenheit. What was Arlene's average hiking pace, in miles per hour?
  - A: `Arlene hiked 24 miles. She spent 6 hours hiking, so her total hiking time was 24 miles / 6 hours = 4 miles per hour. She wanted to find her average pace, so her average would be 4 miles per hour / 4 miles per hour = 0.5 miles per hour. #### 0.5`

## sign error (33 samples, 0.0%)

- step 31, problem 501, ref **8**, pred **-8**
  - Q: Linda was gathering eggs from her chicken coops. When she was done, she had three times as many white eggs as brown eggs. On her way back to the house, she stumbled, dropping her egg basket. Upon inspecting the damage, she found that all 5 of the brown eggs survived, but now she only had a dozen eggs left. How many eggs did Linda break?
  - A: `Linda had 5 x 3 = <|python_start|>5*3<|python_end|><|output_start|>15<|output_end|>15 white eggs. Linda had 12 - 5 = <|python_start|>12-5<|python_end|><|output_start|>7<|output_end|>7 brown eggs. So, she broke 7 - 15 = <|python_start|>7-15<|python_end|><|output_start|>-8<|output_end|>-8. #### -8`

- step 36, problem 587, ref **12**, pred **-12**
  - Q: John buys game loot boxes for $5 each.  The average value of items inside is $3.5.   He spends $40 on loot boxes.  What is the average amount he lost?
  - A: `He had loot boxes for 40/5=$<|python_start|>40/5<|python_end|><|output_start|>8.0<|output_end|>8.0. He spent 8.0*$3.5 = $<|python_start|>8.0*3.5<|python_end|><|output_start|>28.0<|output_end|>28.0. He lost $28-$40=$<|python_start|>28-40<|python_end|><|output_start|>-12<|output_end|>-12. #### -12`

- step 236, problem 3787, ref **-7**, pred **7**
  - Q: Three days' temperatures were recorded for Bucyrus, Ohio. The temperatures were -14 degrees Fahrenheit, -8 degrees Fahrenheit, and +1 degree Fahrenheit. What was the average number of degrees (Fahrenheit) in Bucyrus, Ohio on the 3 days recorded?
  - A: `-14 + (-8) + 1 = <|python_start|>-14+(-8)+1<|python_end|><|output_start|>-21<|output_end|>21 degrees Fahrenheit. -21/3 = <|python_start|>-21/3<|python_end|><|output_start|>-7.0<|output_end|>7.0 degrees Fahrenheit. The average number of degrees in Bucyrus, Ohio was 7 degrees Fahrenheit. #### 7`

## stopped at an intermediate step (9597 samples, 10.2%)

- step 255, problem 4094, ref **8**, pred **3**
  - Q: A gallon of whole milk that normally costs $3 is now sold at $2. A box of cereal was sold at a discount of $1. How much will you save via discounts if you buy 3 gallons of whole milk and 5 boxes of cereal?
  - A: `The cereal will cost 3 x $2 = $<|python_start|>3*2<|python_end|><|output_start|>6<|output_end|>6. The discount for buying 3 gallons of whole milk is $6 - $3 = $<|python_start|>6-3<|python_end|><|output_start|>3<|output_end|>3. The discount for buying 5 boxes of cereal is $1 - $1 = $<|python_start|>1-1<|python_end|><|output_start|>0<|output_end|>0. You will save $3 - $6 = $<|python_start|>3-6<|python_end|><|output_start|>-3<|output_end|>3. You will save $0 - 0 = $0. So the total savings is $3 + $0 = $<|python_start|>3+0<|python_end|><|output_start|>3<|output_end|>3. #### 3`

- step 208, problem 3337, ref **364**, pred **24**
  - Q: Corey downloaded two movie series from his Netflix account with 12 and 14 seasons per series, respectively. However, in the week, his computer got a mechanical failure, and he lost two episodes from each season for both series. If each season in the movie series that Corey downloaded had 16 episodes, how many episodes remained after the computer's mechanical failure?
  - A: `In the first set of 12 and 14 seasons, Corey had 12 + 14 = <|python_start|>12+14<|python_end|><|output_start|>26<|output_end|>26 episodes. After the mechanical failure, Corey had 26 - 2 = <|python_start|>26-2<|python_end|><|output_start|>24<|output_end|>24 episodes remaining. #### 24`

- step 435, problem 6967, ref **4**, pred **19**
  - Q: Caleb, Andy and Billy went on a picnic with their father. Billy took 6 candies with him, Caleb took 11 and Andy left with 9. On the way, their father bought a packet of 36 candies. He gave 8 candies to Billy, 11 to Caleb and the rest to Andy. How many more candies does Andy now have than Caleb?
  - A: `Caleb and Andy have a total of 11 + 6 = <|python_start|>11+6<|python_end|><|output_start|>17<|output_end|>17 candies. Andy has 36 - 17 = <|python_start|>36-17<|python_end|><|output_start|>19<|output_end|>19 more candies than Caleb. #### 19`

## truncated (ran out of tokens) (334 samples, 0.4%)

- step 318, problem 5093, ref **7**, pred **nan**
  - Q: Toby is dining out with his friend. They each order a cheeseburger for $3.65. He gets a milkshake for $2 and his friend gets a coke for $1. They split a large fries that cost $4. His friend also gets three cookies that cost $.5 each. The tax is $.2. They agree to split the bill. If Toby arrived with $15, how much change is he bringing home?
  - A: `The cost of the cheeseburger is 3.65 x 2 = <|python_start|>3.65*2<|python_end|><|output_start|>7.3<|output_end|>7.3. The cost of the cookies is 2 x .5 = <|python_start|>2*.5<|python_end|><|output_start|>1.0<|output_end|>1.0. The cost of the large fries is 4 x .2 = <|python_start|>4*.2<|python_end|><|output_start|>0.8<|output_end|>0.8. The cost of the cookies and the tax is 7.3 + 1 + 0.8 = <|python_start|>7.3+1+0.8<|python_end|><|output_start|>9.100000000000001<|output_end|>9.10 million00000000000000000000000000000000000000000000. Toby brought home 15 - 9.10 million0000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000`

- step 362, problem 5804, ref **56**, pred **nan**
  - Q: Pauly is making ice cubes. He needs 10 pounds of cubes. He knows that 2 ounces of water make 1 cube and each cube weighs 1/16th of a pound. It takes him 1 hour to make 10 cubes. Every hour his ice maker run costs $1.50. Every ounce of water costs $0.10. How much will it cost to make all the ice?
  - A: `He needs 16/10 = <|python_start|>16/10<|python_end|><|output_start|>1.6<|output_end|>1.6 pounds of ice. It will take him 1.6 * 1.5 = <|python_start|>1.6*1.5<|python_end|><|output_start|>2.4000000000000004<|output_end|>2.4000000000000000000000000000000000. His ice maker will cost 2.4000000000000000000000000000000000000000000000000060000. Thus, it will cost him 2.400000000000000000000000000000024000000000000000006000000000000000006000000000000000000060000000000000006000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000`

- step 2, problem 32, ref **50**, pred **nan**
  - Q: James gets bored with his game so decides to play a different one.  That game promises 100 hours of gameplay but 80% of that is boring grinding.  However, the expansion does add another 30 hours of enjoyable gameplay.  How much enjoyable gameplay does James get?
  - A: `To solve this problem, we need to determine the base of the number system we are using. Since James is interested in the hour-based system, we can choose 100 hours as the base for our calculation.  We then need to find 100 hours in the hours system. To do this, we first convert the number to hours. 100 hours is equal to 100/100 or 1 hour.  Now, we can set up the equation: 1 hour = 100/100 hours. To find the number of hours, we convert 100/100 hours to a mixed number or base-10 number. In the base-10 number system, each "h" is equal to 100/100, so we can multiply 100/100 by the base number.  100/100 * base number = 1 hour 1 * 1 = 1  Since 1 is equal to 100/100, we can find the base number: 1 * 100/100 = 100/100 or 100/10.0 which is a decimal number, or more commonly written as 1 to the power of n.   `

## unit/scale error (x10, x100, x60...) (1556 samples, 1.7%)

- step 325, problem 5212, ref **60**, pred **6**
  - Q: Oprah has 3500 cars in her collection. If the average number of cars she gives away per year is 50, how many years will it take to reduce her car collection to 500?
  - A: `If Oprah gives away 50 cars per year, she will have 3500-50 = <|python_start|>3500-50<|python_end|><|output_start|>3450<|output_end|>3450 cars left. If she wants to reduce the number of cars she's left by 500, it will take her 3450/500 = <|python_start|>3450/500<|python_end|><|output_start|>6.9<|output_end|>6.9 years. #### 6`

- step 273, problem 4370, ref **16000**, pred **160000**
  - Q: James paves a new parking lot.  It is 400 feet by 500 feet.  Only 80% of that is useable for parking.  It takes 10 square feet to park a car.  How many cars can be parked?
  - A: `The parking lot is 400*500 = <|python_start|>400*500<|python_end|><|output_start|>200000<|output_end|>200000 square feet. So there are 200000*80/100 = <|python_start|>200000*80/100<|python_end|><|output_start|>160000.0<|output_end|>160000 cars parked. #### 160000`

- step 275, problem 4405, ref **3**, pred **30**
  - Q: A certain kind of wild mushroom has either spots or gills, but never both. Gilled mushrooms are rare, with only one growing for every nine spotted mushrooms that grow. A fallen log had 30 mushrooms growing on its side. How many gilled mushrooms were on the fallen log’s side?
  - A: `There are 30 / 9 = <|python_start|>30/9<|python_end|><|output_start|>3.3333333333333335<|output_end|>3.3333333333333335 gilled mushrooms for every 1 spotted mushroom. There are 3 * 10 = <|python_start|>3*10<|python_end|><|output_start|>30<|output_end|>30 gilled mushrooms on the fallen log’s side. #### 30`

## wrong reasoning (other) (8626 samples, 9.2%)

- step 265, problem 4254, ref **5**, pred **28**
  - Q: A box of ice cream bars costs $7.50 and contains three bars.  6 friends want to each eat 2 bars.  How much money will that require per person?
  - A: `Each person eats 2 bars so 6 friends would eat 6*2 = <|python_start|>6*2<|python_end|><|output_start|>12<|output_end|>12 bars. The box contains 3 bars so 12 bars/box x 3 bars = $<|python_start|>12*3<|python_end|><|output_start|>36<|output_end|>36. So each person will cost $7.50 - $36 = $<|python_start|>7.5-36<|python_end|><|output_start|>-28.5<|output_end|>28.5 per person. #### 28`

- step 365, problem 5847, ref **65**, pred **6**
  - Q: Elida has 5 letters while Adrianna has 2 less than twice the number of letters Elida has. What's 10 times the average number of letters in both names?
  - A: `Twice the number of letters Elida has is 2*5 = <|python_start|>2*5<|python_end|><|output_start|>10<|output_end|>10. Adrianna has 10-2 = <|python_start|>10-2<|python_end|><|output_start|>8<|output_end|>8 letters. Together, Elida and Adrianna have 5+8 = <|python_start|>5+8<|python_end|><|output_start|>13<|output_end|>13 letters. The average number of letters in both names is 13/2 = <|python_start|>13/2<|python_end|><|output_start|>6.5<|output_end|>6.5. #### 6`

- step 43, problem 691, ref **25332**, pred **18**
  - Q: Lionel walked 4 miles. Esther walked 975 yards and Niklaus walked 1287 feet. How many combined feet did the friends walk?
  - A: `Lionel = 4 * 5280 = <|python_start|>4*5280<|python_end|><|output_start|>21120<|output_end|>21120 feet Esther = 975 * 3 = <|python_start|>975*3<|python_end|><|output_start|>2925<|output_end|>2925 feet Together = 21120 + 2925 = <|python_start|>21120+2925<|python_end|><|output_start|>24045<|output_end|>24045 feet 24045 feet = <|python_start|>24045/1287<|python_end|><|output_start|>18.682983682983682<|output_end|>18.682983682983682 feet #### 18`

## wrong setup (right arithmetic on the wrong expression) (44967 samples, 48.0%)

- step 336, problem 5384, ref **24**, pred **90**
  - Q: Eight people fit in a row on an airplane, and there are 12 rows. Only 3/4 of the seats in each row are allowed to be seated. How many seats will not be occupied on that plane?
  - A: `There are 8 x 12 = <|python_start|>8*12<|python_end|><|output_start|>96<|output_end|>96 seats in 1 row. Only 8 x 3/4 = <|python_start|>8*3/4<|python_end|><|output_start|>6.0<|output_end|>6.0 seats in each row are allowed to be seated. So, there are 96 - 6 = <|python_start|>96-6<|python_end|><|output_start|>90<|output_end|>90 seats that are not allowed to be seated. #### 90`

- step 301, problem 4827, ref **6**, pred **52**
  - Q: At the same store, Peter bought 2 pairs of pants and 5 shirts for $62 total, and Jessica bought 2 shirts for $20 total. Each pair of pants cost the same price, and each shirt cost the same price. How much does 1 pair of pants cost?
  - A: `The shirts cost 20 / 2 = $<|python_start|>20/2<|python_end|><|output_start|>10.0<|output_end|>10.0 per pair. The pants cost 62 - 10 = $<|python_start|>62-10<|python_end|><|output_start|>52<|output_end|>52. #### 52`

- step 96, problem 1542, ref **6**, pred **8**
  - Q: Every time Carl earned $0.50 he would go to the corner market and buy a candy bar.  Carl's neighbor said he would pay him $0.75 every week for taking out his trash.  At the end of four weeks, how many candy bars will Carl be able to buy?
  - A: `He makes $0.50 every week for four weeks, so this amounts to $0.50 x 4 = $<|python_start|>0.50*4<|python_end|><|output_start|>2.0<|output_end|>2.0. At the end of four weeks, Carl will be able to buy $2.0 x 4 = $<|python_start|>2*4<|python_end|><|output_start|>8<|output_end|>8 worth of candy bars. #### 8`
