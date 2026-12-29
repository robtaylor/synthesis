module abs_diff (
    input logic [23:0] a, b,
    output logic [23:0] y
);
    assign y = a > b ? a - b : b - a;
endmodule
