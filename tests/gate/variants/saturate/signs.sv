module saturate (
    input logic signed [23:0] a, b,
    output logic signed [23:0] y
);
    logic signed [23:0] sum;
    assign sum = a + b;
    assign y = (a[23] == b[23] && sum[23] != a[23]) ? {a[23], {23{!a[23]}}} : sum;
endmodule
