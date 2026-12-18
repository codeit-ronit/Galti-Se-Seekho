# Baseline cause rubric (manual)

Pipeline part: eval. Written by eval/baseline.py; fill in the verdict by hand (acceptable / not acceptable / unclear).

| Case | Acceptable causes | Named line | Explanation | Verdict |
| --- | --- | --- | --- | --- |
| H01 | QE_DIVIDE_BY_X | L2 | The error occurs on line L2. The student divided both sides of 3y² = 12y by y to get 3y = 12. This step assumes y ≠ 0 and thus discards the possible solution y = 0. The correct approach is to factor: 3y(y - 4) = 0, giving solutions y = 0 and y = 4. Hence, line L2 is the first erroneous step. | |
| H02 | QE_MINUS_B, slip | L3 | In the quadratic formula the numerator should be -b ± √D. Because b = -8, -b = 8, not -8. The student wrote (−8 ± 4)/6, which uses the wrong sign and yields the wrong roots. The correct expression is (8 ± 4)/6, giving x = 2 or x = 2/3. | |
| H03 | POLY_SQUARE_SUM | L2 | Line L2 incorrectly expands (x-2)^2. The correct expansion is (x-2)^2 = x^2 - 4x + 4, not x^2 + 4. Omitting the -4x term leads to the wrong equation and subsequent incorrect solution. | |
| H04 | LIN_TRANSPOSE_SIGN, slip | L2 | Line L2 is incorrect. Starting from 7 − 3x = 1, adding 3x to both sides gives 7 = 1 + 3x, not 3x = 7 + 1. The student moved the term -3x incorrectly, so the subsequent steps are based on a wrong equation. | |
| H05 | AP_NTH_A_PLUS_ND | L2 | Line L2 uses an incorrect formula for the nth term of an arithmetic progression. The correct formula is a_n = a + (n-1)d, not a_n = a + nd. Because of this mistake, the subsequent calculation in L3 is also wrong, leading to an incorrect 15th term of 49 instead of the correct value 46. | |
| H06 | misread, unknown | L1 | Line L1 is incorrect because the problem asks for numbers greater than 4. On a die, only the outcomes 5 and 6 satisfy this, so the favourable outcomes are 2, not 4,5,6. This error leads to the wrong probability in the following lines. | |
