module saturate (
    input logic signed [23:0] a, b,
    output logic signed [23:0] y
);
    logic signed [24:0] sum;
    assign sum = a + b;
    assign y = sum[24] != sum[23] ? {sum[24], {23{!sum[24]}}} : sum[23:0];
endmodule
