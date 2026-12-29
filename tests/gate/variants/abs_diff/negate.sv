module abs_diff (
    input logic [23:0] a, b,
    output logic [23:0] y
);
    logic signed [24:0] d;
    assign d = $signed({1'b0, a}) - $signed({1'b0, b});
    assign y = d < 0 ? 24'(-d) : d[23:0];
endmodule
