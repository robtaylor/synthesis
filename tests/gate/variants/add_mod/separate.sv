module add_mod (
    input logic [31:0] a, b, m,
    output logic [31:0] y
);
    logic signed [33:0] diff;
    assign diff = $signed({2'b0, a}) + $signed({2'b0, b}) - $signed({2'b0, m});
    assign y = diff < 0 ? a + b : diff[31:0];
endmodule
