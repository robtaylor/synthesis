module first_one (
    input logic [31:0] x,
    output logic [4:0] y,
    output logic none
);
    always_comb begin
        y = '0;
        for (int i = 31; i >= 0; i--) if (x[i]) y = 5'(i);
        none = x == '0;
    end
endmodule
