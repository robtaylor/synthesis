module abs_diff (
    input logic [23:0] a, b,
    output logic [23:0] y
);
    logic [23:0] high, low;
    assign high = a > b ? a : b;
    assign low = a > b ? b : a;
    assign y = high - low;
endmodule
