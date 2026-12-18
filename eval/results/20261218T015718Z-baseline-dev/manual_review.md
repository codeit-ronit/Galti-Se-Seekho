# Baseline cause rubric (manual)

Pipeline part: eval. Written by eval/baseline.py; fill in the verdict by hand (acceptable / not acceptable / unclear).

| Case | Acceptable causes | Named line | Explanation | Verdict |
| --- | --- | --- | --- | --- |
| D01 | QE_DIVIDE_BY_X | M1 | The student divided both sides of x² = 6x by x (margin note M1). Dividing by a variable can discard the possibility that the variable equals zero, so the step loses the solution x = 0. The correct solutions are x = 0 and x = 6; the error is the division by x without checking the case x = 0. | |
| D02 | QE_MINUS_B, slip | L3 | In the quadratic formula x = [-b ± √D]/(2a). With b = -7, -b = 7, but the student wrote (−7 ± 5)/4, using the wrong sign. The correct expression is (7 ± 5)/4, yielding x = 3 or x = 1/2. Hence the first error is on line L3. | |
| D03 | QE_SQRT_ONE_ROOT | L2 | The step from x² = 9 to x = √9 is incomplete because taking the square root of both sides yields x = ±√9, i.e., x = ±3. By writing only x = √9, the negative solution is omitted, so L2 is erroneous. | |
| D04 | POLY_SQUARE_SUM | L2 | Line L2 incorrectly expands (x+3)^2 as x^2+9, omitting the middle term 6x. The correct expansion is x^2+6x+9=25, so the error first appears on line L2. | |
| D05 | QE_DISC_PLUS, slip | L2 | Line L2 incorrectly computes the discriminant. The quadratic formula uses D = b² − 4ac, but the student wrote D = b² + 4ac, giving 25 + 24 = 49. The correct calculation is D = 25 − 24 = 1, which changes the subsequent solutions. | |
| D06 | LIN_TRANSPOSE_SIGN, slip | L2 | The student incorrectly changed the original equation 5 − 2x = 1 to 2x = 6. Adding 2x to both sides gives 5 = 1 + 2x, and subtracting 1 yields 2x = 4. Thus the first erroneous step is line L2. | |
| D07 | none (no error) | none | The student's work contains no mistakes. Each step correctly factors the quadratic 2x²‑7x+3, leading to (2x‑1)(x‑3)=0 and the solutions x=1/2 and x=3. | |
| D08 | slip | L3 | Line L3 incorrectly states the solution as x = 9. From the equation 3(x‑2)=12, dividing by 3 gives x‑2=4, so x=6, which was correctly found on line L2. The final statement should be ∴ x = 6, not 9. | |
| D09 | slip | L3 | In line L3 the student writes 4x = 25, but the previous line shows 4x = 19 + 5. Since 19 + 5 equals 24, the correct equation is 4x = 24. This arithmetic mistake propagates to the subsequent steps, giving an incorrect solution. | |
| D10 | AP_NTH_A_PLUS_ND | L2 | The formula for the nth term of an arithmetic progression is a_n = a + (n-1)d. The student wrote a_n = a + nd, omitting the "-1" factor. This error propagates to the calculation of a_{10}, leading to an incorrect value of 43 instead of the correct 39. | |
| D13 | PROB_ONE_PRIME | L2 | Line L2 incorrectly lists the event E as {1,3,5}. The prime numbers on a die are 2, 3, and 5, so the correct set should be {2,3,5}. Including 1 (which is not prime) and omitting 2 makes the subsequent probability calculation wrong. | |
