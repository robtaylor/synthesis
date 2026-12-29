// Sums that are used both by themselves and in another sum, with cuts and signs on the way.
module shared_sums (
    input logic [31:0] a, b, m,
    input logic signed [11:0] s, t,
    output logic [31:0] reduced,
    output logic [31:0] cut_sum, cut_diff,
    output logic signed [15:0] first, second, third
);
    logic [32:0] sum, diff;
    assign sum = a + b;
    assign diff = sum - {1'b0, m};
    assign reduced = diff[32] ? sum[31:0] : diff[31:0];

    // The carry out of the first sum is lost before the second one.
    logic [31:0] narrow;
    assign narrow = a - m;
    assign cut_sum = narrow;
    assign cut_diff = {16'b0, narrow[15:0]} + b;

    // Each one uses the one before.
    assign first = s - t;
    assign second = first + 16'(s) * 3;
    assign third = second - first;
endmodule
