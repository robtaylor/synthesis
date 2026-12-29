module blend (
    input logic [9:0] a, b, w,
    output logic [20:0] y
);
    always_comb begin
        y = {11'b0, b};
        for (int i = 0; i < 10; i++) y += 21'(w[i] ? a : b) << i;
    end
endmodule
