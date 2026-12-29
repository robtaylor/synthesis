module add_mod (
    input logic [31:0] a, b, m,
    output logic [31:0] y
);
    logic [32:0] sum;
    assign sum = a + b;
    assign y = sum >= m ? 32'(sum - m) : sum[31:0];
endmodule
