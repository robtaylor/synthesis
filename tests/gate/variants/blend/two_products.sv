module blend (
    input logic [9:0] a, b, w,
    output logic [20:0] y
);
    assign y = a * w + b * (11'd1024 - w);
endmodule
