module ones (
    input logic [47:0] x,
    output logic [5:0] y
);
    always_comb begin
        y = '0;
        for (int i = 0; i < 48; i++) if (x[i]) y = y + 6'd1;
    end
endmodule
