module blend (
    input logic [9:0] a, b, w,
    output logic [20:0] y
);
    assign y = 21'($signed({11'b0, b, 10'b0}) + $signed({1'b0, w}) * ($signed({1'b0, a}) - $signed({1'b0, b})));
endmodule
