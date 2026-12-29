module add_choice (
    input logic [31:0] a, b, c, d,
    input logic s,
    output logic [31:0] y
);
    assign y = s ? a + b : c + d;
endmodule
