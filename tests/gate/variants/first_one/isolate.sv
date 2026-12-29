module first_one (
    input logic [31:0] x,
    output logic [4:0] y,
    output logic none
);
    logic [31:0] lowest;
    assign lowest = x & (~x + 32'd1);
    always_comb begin
        y = '0;
        for (int i = 0; i < 32; i++) if (lowest[i]) y |= 5'(i);
        none = x == '0;
    end
endmodule
