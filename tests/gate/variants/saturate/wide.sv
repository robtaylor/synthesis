module saturate (
    input logic signed [23:0] a, b,
    output logic signed [23:0] y
);
    logic signed [24:0] sum;
    assign sum = a + b;
    assign y = sum > 25'sd8388607 ? 24'sh7fffff : sum < -25'sd8388608 ? 24'sh800000 : sum[23:0];
endmodule
