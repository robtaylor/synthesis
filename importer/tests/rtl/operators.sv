// Every operator, on mixed widths and signs.
module operators (
    input  logic        [7:0]  a,
    input  logic        [4:0]  b,
    input  logic signed [7:0]  c,
    input  logic signed [4:0]  d,
    output logic        [11:0] add_u, add_s, add_mixed, sub_u, sub_s, chain,
    output logic        [5:0]  narrow_add, narrow_mul,
    output logic        [15:0] mul_u, mul_s, mul_mixed, mul_add,
    output logic        [8:0]  neg_u, neg_s, inv,
    output logic        [7:0]  and_, or_, xor_, xnor_, and_s,
    output logic        [7:0]  shl, shr, sshr, sshr_u, shl_big, shr_big,
    output logic        [15:0] shl_wide, sshr_wide,
    output logic               lt_u, lt_s, lt_mixed, le_s, gt_u, ge_s, eq_, ne_, eq_s,
    output logic               r_and, r_or, r_xor, r_nand, r_nor, r_xnor, l_and, l_or, l_not,
    output logic        [7:0]  cond, part, idx,
    output logic               bit_
);
    assign add_u = a + b;
    assign add_s = c + d;
    assign add_mixed = a + d;
    assign sub_u = a - b;
    assign sub_s = c - d;
    assign chain = a + b - c + d + 12'd7;
    assign narrow_add = a + c;
    assign narrow_mul = a * c;
    assign mul_u = a * b;
    assign mul_s = c * d;
    assign mul_mixed = a * d;
    assign mul_add = c * d + c + 16'sd3;
    assign neg_u = -b;
    assign neg_s = -c;
    assign inv = ~a;
    assign and_ = a & b;
    assign or_ = a | b;
    assign xor_ = a ^ b;
    assign xnor_ = a ~^ b;
    assign and_s = c & d;
    assign shl = a << b;
    assign shr = a >> b;
    assign sshr = c >>> b;
    assign sshr_u = a >>> b;
    assign shl_big = a << a;
    assign shr_big = c >> a;
    assign shl_wide = c << b;
    assign sshr_wide = c >>> b[2:0];
    assign lt_u = a < b;
    assign lt_s = c < d;
    assign lt_mixed = a < d;
    assign le_s = c <= d;
    assign gt_u = a > b;
    assign ge_s = c >= d;
    assign eq_ = a == b;
    assign ne_ = a != b;
    assign eq_s = c == d;
    assign r_and = &a;
    assign r_or = |a;
    assign r_xor = ^a;
    assign r_nand = ~&a;
    assign r_nor = ~|a;
    assign r_xnor = ~^a;
    assign l_and = a && b;
    assign l_or = a || b;
    assign l_not = !a;
    assign cond = b[0] ? a : c;
    assign part = {a, b, c, d, 6'd5} >> 3;
    assign idx = {8'd0, a, 8'd0} >> b[3:0];
    assign bit_ = a[b[2:0]];
endmodule
