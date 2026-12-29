module rotate (
    input logic [31:0] x,
    input logic [4:0] n,
    output logic [31:0] y
);
    assign y = (x >> n) | (x << (6'd32 - n));
endmodule
