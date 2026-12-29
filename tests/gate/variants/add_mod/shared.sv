module add_mod (
    input logic [31:0] a, b, m,
    output logic [31:0] y
);
    logic [32:0] sum;
    logic [33:0] diff;
    assign sum = a + b;
    assign diff = sum - m;
    assign y = diff[33] ? sum[31:0] : diff[31:0];
endmodule
